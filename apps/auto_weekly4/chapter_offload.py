"""章末只卸载长工具结果；保留消息、调用参数和调用/结果配对。"""

import json
import logging
from collections import defaultdict
from pathlib import Path

from agentscope.message import TextBlock, ToolCallBlock, ToolResultBlock

from .boundary import BoundaryError

logger = logging.getLogger(__name__)
CHAPTERS = tuple(f"{number:02}" for number in range(1, 7))


def chapter_materials(chapter):
    """返回相对工作区的文件和目录；公共统计与 Skill 不属于章末清理范围。"""
    files = {f"report/chapters/{chapter}.md"}
    directories = ()
    if chapter in {"01", "06"}:
        first = 2 if chapter == "01" else 1
        files.update(f"report/chapters/{number:02}.md" for number in range(first, 6))
    elif chapter == "02":
        files.add("report/prepared/02-标签统计分析.json")
    elif chapter == "03":
        directories = ("report/prepared/03-用户洞察", "report/analysis/03")
    elif chapter == "04":
        files.update(
            {"report/prepared/04-通话转化漏斗.json", "report/model_inputs/04-案例.json"}
        )
    elif chapter == "05":
        files.add("report/prepared/05-话术质量.json")
        directories = ("report/prepared/05-话术分析", "report/analysis/05")
    return files, directories


class ChapterResultOffloader:
    """复用会话卸载器，不调用模型，也不改现有 summary 或磁盘来源文件。"""

    def __init__(self, boundary, offloader, agent_name):
        self.boundary, self.offloader, self.agent_name = boundary, offloader, agent_name

    def material_path(self, call, chapter):
        """仅依据受控工具的输入路径选结果；不解析结果正文来猜测归属。"""
        try:
            arguments = json.loads(call.input)
            if not isinstance(arguments, dict):
                return None
            path = arguments.get("file_path" if call.name == "Read" else "path")
            if not isinstance(path, str):
                return None
            # 兼容旧会话保存的宿主绝对路径，仅接受当前工作区内部路径。
            if Path(path).is_absolute():
                path = self.boundary.relative(path)
            path = self.boundary.relative(self.boundary.resolve(path))
        except (ValueError, OSError):
            return None
        files, directories = chapter_materials(chapter)
        if path in files or any(self.boundary.under(path, d) for d in directories):
            return path
        return None

    @staticmethod
    def reference(source, archive):
        return (
            f"本章工具结果已归档。原材料：{source}；历史输出：{archive}。"
            "仅在需要核验时回查；归档不补回 Read 已截断的行尾。"
        )

    async def finish(self, chapter, state):
        if not isinstance(chapter, str) or chapter not in CHAPTERS:
            raise BoundaryError("chapter 必须为 01 至 06 的两位字符串")
        if state is None or f"sessions/{state.session_id}" != self.boundary.session:
            raise BoundaryError("缺少当前会话的 AgentState，未卸载章节材料")
        target = self.boundary.resolve(f"report/chapters/{chapter}.md")
        if not target.is_file() or not target.read_text(encoding="utf-8").strip():
            raise BoundaryError(f"请先保存非空章节 report/chapters/{chapter}.md")

        # 同一回复可能把多轮工具积累在一个消息中，必须按 block ID 配对。
        calls, results = defaultdict(list), defaultdict(list)
        for message in state.context:
            if message.role != "assistant" or message.name != self.agent_name:
                continue
            for block in message.get_content_blocks():
                if isinstance(block, ToolCallBlock):
                    calls[block.id].append(block)
                elif isinstance(block, ToolResultBlock):
                    results[block.id].append(block)

        replacements = []
        for identifier, paired_results in results.items():
            paired_calls = calls.get(identifier, [])
            if len(paired_calls) != 1 or len(paired_results) != 1:
                continue
            call, result = paired_calls[0], paired_results[0]
            if (
                call.name not in {"Read", "Grep"}
                or result.name != call.name
                or call.state != "finished"
                or result.state != "success"
                or result.metadata.get("chapter_offload")
            ):
                continue
            if isinstance(result.output, str):
                original = result.output
            elif all(isinstance(block, TextBlock) for block in result.output):
                original = "".join(block.text for block in result.output)
            else:
                continue
            source = self.material_path(call, chapter)
            if source is None:
                continue
            expected = f"{self.boundary.session}/tool_result-{identifier}.txt"
            if len(original) <= len(self.reference(source, expected)):
                continue

            archive = await self.offloader.offload_tool_result(
                state.session_id, result.model_copy(deep=True)
            )
            reference = self.reference(source, archive)
            if len(reference) < len(original):
                replacements.append((result, reference, source, archive, len(original)))

        # 所有 await（文件归档）结束后才提交，失败/取消不留下半替换的上下文。
        # 保留 block ID、状态、时间与调用参数；新 metadata 随官方状态一起持久化。
        removed = 0
        for result, reference, source, archive, original_chars in replacements:
            result.output = reference
            result.metadata["chapter_offload"] = {
                "chapter": chapter,
                "source_path": source,
                "archive_path": archive,
                "original_chars": original_chars,
            }
            removed += original_chars - len(reference)
        logger.info(
            "章节工具结果卸载：chapter=%s results=%d removed_chars=%d",
            chapter,
            len(replacements),
            removed,
        )
        return {
            "chapter": chapter,
            "offloaded_results": len(replacements),
            "removed_chars": removed,
        }
