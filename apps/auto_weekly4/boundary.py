"""app4 的文件边界和模型侧路径视图；不改变宿主原件及持久化历史。"""

import json
import ntpath
import os
import sys
from pathlib import Path, PurePosixPath
from typing import Any

from .config import ROOT
from .message_format import CompatibleChatFormatter

WORKSPACE_INSTRUCTIONS = (
    "<workspace>当前工作区根为 .。报告使用 report/，临时笔记使用 scratch/；"
    "激活的 Skill 只读，data/ 与本会话 sessions/ 只用于读取卸载材料。"
    "不能修改范围、原始证据、Skill、SQL 或宿主状态。无需创建项目、Git 仓库"
    "或 Python 环境。不要遍历 archive。只使用工作区相对路径。</workspace>"
)


class BoundaryError(ValueError):
    """模型请求了未开放的位置或操作。"""


class WorkspaceBoundary:
    """只开放当前报告、当前 Skill 和本会话的卸载材料。

    这是可信宿主上的应用边界，不是抵御宿主恶意进程的 OS 沙箱。
    每次实际 I/O 前重新检查路径；模型没有创建链接或执行代码的入口。
    """

    def __init__(self, workdir, skill_dir, session_id):
        self.root = Path(workdir).resolve()
        self.skill = self.relative(Path(skill_dir))
        if not self.skill.startswith("skills/"):
            raise BoundaryError("Skill 必须位于当前会话的 skills 目录")
        if (
            not session_id
            or any(c in session_id for c in "/\\")
            or session_id in {".", ".."}
        ):
            raise BoundaryError("无效的会话标识")
        self.session = f"sessions/{session_id}"
        self.writable = ("report/analysis", "report/chapters", "scratch")

    def relative(self, path):
        """内部真实路径转模型相对路径；不跟随末端符号链接。"""
        try:
            return Path(os.path.abspath(path)).relative_to(self.root).as_posix()
        except ValueError:
            # macOS /var 与 /private/var 是同一宿主目录的系统别名。
            try:
                return Path(path).resolve().relative_to(self.root).as_posix()
            except ValueError as exc:
                raise BoundaryError("路径不属于当前工作区") from exc

    @staticmethod
    def under(name, prefix):
        return name == prefix or name.startswith(prefix + "/")

    def allowed(self, name, *, write=False):
        parts = PurePosixPath(name).parts
        if any(p.startswith(".") or p == "__pycache__" for p in parts):
            return False
        if write:
            return any(self.under(name, p) for p in self.writable)
        return any(
            self.under(name, p)
            for p in ("report", "scratch", "data", self.skill, self.session)
        )

    @staticmethod
    def validate_relative(name):
        """校验路径语法；也用于尚未匹配文件的 Glob pattern。"""
        if not isinstance(name, str) or not name or "\x00" in name:
            raise BoundaryError("请提供工作区相对路径")
        if ntpath.isabs(name) or ntpath.splitdrive(name)[0] or "\\" in name:
            raise BoundaryError("只接受工作区相对路径，不接受绝对路径")
        parts = PurePosixPath(name).parts
        if ".." in parts:
            raise BoundaryError("不允许使用 .. 越过目录边界")
        return PurePosixPath(name)

    def resolve(self, name, *, write=False, search=False):
        """只接受相对路径；拒绝 ..、符号链接和硬链接到其他位置的文件。"""
        value = self.validate_relative(name)
        parts = value.parts
        normalized = PurePosixPath(name).as_posix()
        # 根目录和 Skill 父目录仅供列举；walk 会过滤每个子项。
        ancestor = search and (
            normalized == "." or self.skill.startswith(normalized + "/")
        )
        if not ancestor and not self.allowed(normalized, write=write):
            raise BoundaryError(
                "该位置未开放，或不允许写入；请使用 report/analysis、report/chapters 或 scratch"
            )
        current = self.root
        for part in parts:
            current /= part
            if current.is_symlink():
                raise BoundaryError("不允许访问符号链接")
        if current.is_file() and current.stat().st_nlink > 1:
            raise BoundaryError("不允许访问多重硬链接文件")
        return current

    def files(self, name="."):
        """列举允许读取的文件；不遍历隐藏区域，也不跟随链接。"""
        base = self.resolve(name, search=True)
        if base.is_file():
            self.resolve(self.relative(base))
            return [base]
        if not base.is_dir():
            raise BoundaryError("搜索目录不存在，请核对相对路径")
        result = []
        for directory, directories, filenames in os.walk(base, followlinks=False):
            kept = []
            for child in directories:
                path = Path(directory) / child
                rel = self.relative(path)
                if path.is_symlink():
                    continue
                if (
                    self.allowed(rel)
                    or self.skill.startswith(rel + "/")
                    or self.session.startswith(rel + "/")
                ):
                    kept.append(child)
            directories[:] = kept
            for child in filenames:
                path = Path(directory) / child
                rel = self.relative(path)
                if (
                    self.allowed(rel)
                    and not path.is_symlink()
                    and path.stat().st_nlink == 1
                ):
                    result.append(path)
        return sorted(result)

    def check_tree(self, path):
        """宿主写入/执行前检查整棵材料树，避免旧链接绕过工具入口。"""
        path = self.resolve(self.relative(path), search=True)
        current = path
        while current != self.root:
            if current.is_symlink():
                raise BoundaryError("工作材料包含符号链接，未执行操作")
            current = current.parent
        if path.is_file() and path.stat().st_nlink > 1:
            raise BoundaryError("工作材料包含硬链接，未执行操作")
        for directory, directories, filenames in os.walk(path, followlinks=False):
            for child in directories + filenames:
                item = Path(directory) / child
                if item.is_symlink() or (item.is_file() and item.stat().st_nlink > 1):
                    raise BoundaryError("工作材料包含链接，未执行操作")


class PathView:
    """仅转换展示副本，不就地改写消息、工具结果或原始业务文件。"""

    def __init__(self, workdir, env_file, values):
        self.replacements = []
        # 精确的敏感路径优先于较短的目录前缀。
        for path, replacement in (
            (str(Path(env_file).absolute()), "[host-config]"),
            (str(Path(env_file).resolve()), "[host-config]"),
            (str(ROOT / ".venv/bin/python"), "[host-python]"),
            (sys.executable, "[host-python]"),
            (str(Path(sys.executable).resolve()), "[host-python]"),
        ):
            self.replacements.append((path, replacement))
        for path in {str(Path(workdir).absolute()), str(Path(workdir).resolve())}:
            self.replacements.extend(((path + "/", ""), (path, ".")))
        self.replacements.extend(
            ((str(ROOT), "[host-project]"), (str(Path.home()), "[host-home]"))
        )
        for key, value in values.items():
            if value and key.upper().endswith(("KEY_PATH", "ENV_FILE")):
                self.replacements.insert(0, (str(value), "[host-config]"))
            if value and any(
                word in key.upper()
                for word in ("PASSWORD", "TOKEN", "SECRET", "API_KEY")
            ):
                self.replacements.insert(0, (str(value), "[REDACTED]"))

    def text(self, value):
        for source, replacement in self.replacements:
            value = value.replace(source, replacement)
            # 兼容旧 tool_call 参数字符串中转义的中文宿主路径。
            escaped = json.dumps(source, ensure_ascii=True)[1:-1]
            value = value.replace(escaped, replacement)
        return value

    def project(self, value):
        if isinstance(value, str):
            if value.startswith("data:") and ";base64," in value:
                return value
            return self.text(value)
        if isinstance(value, list):
            return [self.project(item) for item in value]
        if isinstance(value, dict):
            if value.get("type") == "base64":
                return value.copy()
            if "arguments" in value and isinstance(value["arguments"], str):
                value = value.copy()
                try:
                    arguments = json.loads(value["arguments"])
                    value["arguments"] = json.dumps(
                        self.project(arguments), ensure_ascii=False
                    )
                except (ValueError, TypeError):
                    pass
            return {key: self.project(item) for key, item in value.items()}
        return value

    def chunk(self, chunk):
        return type(chunk).model_validate(self.project(chunk.model_dump(mode="json")))


class WorkspaceFormatter(CompatibleChatFormatter):
    """在普通推理、压缩和结构化回退共用的 HTTP 消息入口做展示投影。"""

    view: Any

    async def format(self, msgs):
        return self.view.project(await super().format(msgs))


class SessionOffloader:
    """复用官方卸载格式，但限制会话和工具结果文件名，返回相对引用。"""

    def __init__(self, workspace, boundary):
        self.workspace, self.boundary = workspace, boundary

    def check(self, session_id):
        if f"sessions/{session_id}" != self.boundary.session:
            raise BoundaryError("只能卸载当前会话的材料")
        self.boundary.check_tree(self.boundary.root / self.boundary.session)

    async def offload_context(self, session_id, msgs):
        self.check(session_id)
        return self.boundary.relative(
            await self.workspace.offload_context(session_id, msgs)
        )

    async def offload_tool_result(self, session_id, tool_result):
        self.check(session_id)
        if any(c in tool_result.id for c in "/\\\x00"):
            raise BoundaryError("工具结果标识不能包含路径分隔符")
        return self.boundary.relative(
            await self.workspace.offload_tool_result(session_id, tool_result)
        )

    async def offload_data_block(self, block):
        self.boundary.check_tree(self.boundary.root / "data")
        return await self.workspace.offload_data_block(block)
