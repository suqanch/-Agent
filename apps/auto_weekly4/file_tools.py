"""模型只接触相对路径；原生文件工具在边界检查之后复用。"""

import asyncio
import copy
import fnmatch
import os
from functools import lru_cache
from pathlib import PurePosixPath

from agentscope.message import TextBlock, ToolResultState
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import (
    Edit,
    Glob,
    Grep,
    LocalBackend,
    Read,
    ToolBase,
    ToolChunk,
    Write,
)

from .boundary import BoundaryError


def failure(message, reason="boundary_denied"):
    return ToolChunk(
        content=[TextBlock(text=message)],
        state=ToolResultState.ERROR,
        metadata={"reason": reason},
    )


class FileBackend(LocalBackend):
    """在原生 Read/Write/Edit 真正访问文件时再次校验。"""

    def __init__(self, boundary):
        self.boundary = boundary

    def checked(self, path, *, write=False):
        return str(self.boundary.resolve(self.boundary.relative(path), write=write))

    async def read_file(self, path):
        return await super().read_file(self.checked(path))

    async def write_file(self, path, data):
        await super().write_file(self.checked(path, write=True), data)

    async def file_exists(self, path):
        return await super().file_exists(self.checked(path))

    async def is_dir(self, path):
        return await super().is_dir(self.checked(path))

    async def stat_mtime(self, path):
        return await super().stat_mtime(self.checked(path))


class RelativeFileTool(ToolBase):
    """保持文件读取缓存和 diff 行为，但不向模型暴露原生绝对路径协议。"""

    def __init__(self, native, boundary, view):
        super().__init__()
        self.native, self.boundary, self.view = native, boundary, view
        self.name = native.name
        self.description = (
            f"{self.name} a file using its workspace-relative file_path. "
            "Skill resources and source evidence are read-only. Only "
            "report/analysis/, report/chapters/ and scratch/ are writable. "
            "Absolute paths, parent traversal and symbolic links are refused. "
            "Read existing files before changing them."
        )
        self.input_schema = copy.deepcopy(native.input_schema)
        self.input_schema["properties"]["file_path"]["description"] = (
            "Path relative to the session workspace, e.g. report/chapters/03.md"
        )
        self.input_schema["additionalProperties"] = False
        self.is_read_only = native.is_read_only
        self.is_concurrency_safe = native.is_concurrency_safe
        self.is_state_injected = True

    async def check_permissions(self, tool_input, context):
        try:
            self.boundary.resolve(tool_input["file_path"], write=not self.is_read_only)
        except (BoundaryError, KeyError) as exc:
            return PermissionDecision(
                behavior=PermissionBehavior.DENY, message=str(exc)
            )
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW, message="已通过会话文件边界检查"
        )

    async def call(self, _agent_state=None, **kwargs):
        try:
            path = self.boundary.resolve(
                kwargs["file_path"], write=not self.is_read_only
            )
            result = await self.native.call(
                **{**kwargs, "file_path": str(path)}, _agent_state=_agent_state
            )
            # context.jsonl 是历史证据；只清理返回副本，不改磁盘原件。
            return self.view.chunk(result)
        except (BoundaryError, OSError) as exc:
            return failure(self.view.text(str(exc)))


def matches_path(pattern, name):
    """逐路径段匹配 * / ? / **；单个 * 不跨越目录分隔符。"""
    pattern_parts, name_parts = PurePosixPath(pattern).parts, PurePosixPath(name).parts

    @lru_cache(None)
    def match(i, j):
        if i == len(pattern_parts):
            return j == len(name_parts)
        if pattern_parts[i] == "**":
            return match(i + 1, j) or (j < len(name_parts) and match(i, j + 1))
        return (
            j < len(name_parts)
            and fnmatch.fnmatchcase(name_parts[j], pattern_parts[i])
            and match(i + 1, j + 1)
        )

    return match(0, 0)


class RelativeGlob(ToolBase):
    name = "Glob"
    description = "Search allowed files with a relative pattern and optional relative path. No matches means lookup failed: inspect the index or change the pattern instead of repeating the call."
    is_read_only = True
    is_concurrency_safe = True

    def __init__(self, boundary):
        super().__init__()
        self.boundary = boundary
        self.input_schema = copy.deepcopy(Glob.input_schema)
        self.input_schema["additionalProperties"] = False
        self.input_schema["properties"]["pattern"]["description"] = (
            "Workspace-relative filename pattern, e.g. report/**/*.json; absolute patterns are refused."
        )
        self.input_schema["properties"]["path"]["description"] = (
            "Workspace-relative base directory; defaults to ."
        )

    async def check_permissions(self, tool_input, context):
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW, message="只列举允许的会话材料"
        )

    async def call(self, pattern, path=".", head_limit=None, offset=0):
        try:
            # resolve 校验相对语法；通配符只参与后续匹配，不参与越界解析。
            self.boundary.validate_relative(pattern)
            base = self.boundary.resolve(path or ".", search=True)
            files = [
                p
                for p in self.boundary.files(path or ".")
                if matches_path(pattern, p.relative_to(base).as_posix())
            ]
            files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            if not files:
                result = failure(
                    f"未找到匹配文件：pattern={pattern}，path={path or '.'}。"
                    "查找尚未完成；请读专题索引、核对目录或扩大匹配范围，不要原样重复调用。",
                    "no_matches",
                )
                result.metadata["match_count"] = 0
                return result
            if offset < 0 or (head_limit is not None and head_limit < 0):
                return failure(
                    "offset 和 head_limit 必须为非负数", "invalid_pagination"
                )
            limit = 250 if head_limit is None else head_limit
            selected = files[offset : offset + limit] if limit else files[offset:]
            text = "\n".join(self.boundary.relative(p) for p in selected)
            if not selected:
                text = (
                    f"匹配到 {len(files)} 个文件，但本页为空；请减小 offset={offset}。"
                )
            elif offset + len(selected) < len(files):
                text += f"\n[结果未读完：共 {len(files)} 个，下一页 offset={offset + len(selected)}]"
            return ToolChunk(
                content=[TextBlock(text=text)],
                state=ToolResultState.SUCCESS,
                metadata={"match_count": len(files), "returned_count": len(selected)},
            )
        except (BoundaryError, OSError) as exc:
            # 不返回宿主异常路径。
            return failure(
                str(exc)
                if isinstance(exc, BoundaryError)
                else "搜索文件失败，请核对相对目录"
            )


class RelativeGrep(Grep):
    """只把已经过滤的文件列表交给 rg，避免搜索内部日志和其他目录。"""

    def __init__(self, boundary, view):
        super().__init__()
        self.boundary, self.view = boundary, view
        self.input_schema = copy.deepcopy(Grep.input_schema)
        self.input_schema["additionalProperties"] = False
        self.input_schema["properties"]["path"]["description"] = (
            "Workspace-relative file or directory; defaults to ."
        )
        self.description = "Search allowed session files using a regex pattern. path is workspace-relative. No matches requires checking the path or changing the search."

    async def call(self, pattern, path=None, **kwargs):
        try:
            self.boundary.resolve(path or ".", search=True)
            result = await super().call(pattern, path=path or ".", **kwargs)
            if result.metadata.get("reason") == "no_matches":
                result.state = ToolResultState.ERROR
            return self.view.chunk(result)
        except (BoundaryError, OSError) as exc:
            return failure(self.view.text(str(exc)))

    async def _run_ripgrep(self, args, search_path, timeout=30):
        paths = self.boundary.files(search_path)
        if not paths:
            return []
        # 不读取宿主 rg 配置，也不让模型指定可执行文件或附加任意选项。
        environment = {"PATH": "/opt/homebrew/bin:" + os.defpath, "LANG": "en_US.UTF-8"}
        process = await asyncio.create_subprocess_exec(
            "rg",
            *args,
            "--",
            *(str(p) for p in paths),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=environment,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
        except TimeoutError as exc:
            if process.returncode is None:
                process.kill()
                await process.communicate()
            raise RuntimeError("搜索超时，请缩小相对目录或匹配范围") from exc
        except BaseException:
            if process.returncode is None:
                process.kill()
                await process.communicate()
            raise
        if process.returncode not in (0, 1):
            raise RuntimeError(self.view.text(stderr.decode("utf-8", errors="replace")))
        return stdout.decode("utf-8", errors="replace").splitlines()


def file_tools(boundary, view):
    backend = FileBackend(boundary)
    return [
        *(
            RelativeFileTool(cls(backend=backend), boundary, view)
            for cls in (Read, Write, Edit)
        ),
        RelativeGlob(boundary),
        RelativeGrep(boundary, view),
    ]
