"""Create the fixed app5 report plan directly in official AgentState tasks."""

from dataclasses import dataclass
from pathlib import Path

from agentscope.state import AgentState, Task

PLAN_VERSION = "auto-weekly-report-v2-host-2"
COMPATIBLE_PLAN_VERSIONS = {"auto-weekly-report-v2-host-1", PLAN_VERSION}


class TaskPlanConflict(RuntimeError):
    """A session already contains tasks that are not this fixed plan."""


@dataclass(frozen=True)
class TaskSpec:
    id: str
    owner: str
    subject: str
    blocked_by: tuple[str, ...]
    description: str
    outputs: tuple[str, ...]


def _skill_file(skill_dir, relative):
    """Return one explicit Skill input path for a Worker task."""
    return str(Path(skill_dir) / relative)


def _input_list(paths):
    """Render an ordered, closed input list; its first item must be read first."""
    return "按顺序读取" + "、".join(f"`{path}`" for path in paths)


def _static_specs(skill_dir, index03, index05):
    common = _skill_file(skill_dir, "prompts/00-通用规则.md")
    fields = _skill_file(skill_dir, "references/prepared字段说明.md")
    analysis03 = [f"report/analysis/03/{item['文件']}" for item in index03]
    analysis05 = [f"report/analysis/05/{item['文件']}" for item in index05]
    return [
        TaskSpec(
            "1",
            "DataWorker",
            "生成第02章标签统计分析",
            (),
            _input_list(
                [
                    common,
                    _skill_file(skill_dir, "prompts/02-标签统计分析.md"),
                    fields,
                    "report/prepared/统计.json",
                    "report/prepared/02-标签统计分析.json",
                    "report/prepared/SQL聚合分析/02.json",
                ]
            )
            + "，直接写入`report/chapters/02.md`。",
            ("report/chapters/02.md",),
        ),
        TaskSpec(
            "7",
            "Writer",
            "汇总第03章用户洞察",
            ("2", "3", "4", "5", "6"),
            _input_list(
                [
                    common,
                    _skill_file(skill_dir, "prompts/03-用户洞察.md"),
                    *analysis03,
                    "report/prepared/统计.json",
                    "report/prepared/SQL聚合分析/03.json",
                ]
            )
            + "，直接写入`report/chapters/03.md`。",
            ("report/chapters/03.md",),
        ),
        TaskSpec(
            "8",
            "DataWorker",
            "生成第04章通话转化漏斗",
            ("7",),
            _input_list(
                [
                    common,
                    _skill_file(skill_dir, "prompts/04-通话转化漏斗.md"),
                    fields,
                    "report/prepared/统计.json",
                ]
            )
            + "，不读取通话材料，直接写入`report/chapters/04.md`。",
            ("report/chapters/04.md",),
        ),
        TaskSpec(
            "14",
            "Writer",
            "汇总第05章话术质量",
            ("9", "10", "11", "12", "13"),
            _input_list(
                [
                    common,
                    _skill_file(skill_dir, "prompts/05-话术质量.md"),
                    *analysis05,
                    "report/prepared/统计.json",
                ]
            )
            + "，直接写入`report/chapters/05.md`。",
            ("report/chapters/05.md",),
        ),
        TaskSpec(
            "15",
            "Writer",
            "生成第01章经营总览",
            ("1", "7", "8", "14"),
            _input_list(
                [
                    common,
                    _skill_file(skill_dir, "prompts/01-经营总览.md"),
                    "report/chapters/02.md",
                    "report/chapters/03.md",
                    "report/chapters/04.md",
                    "report/chapters/05.md",
                ]
            )
            + "，汇总并直接写入`report/chapters/01.md`。",
            ("report/chapters/01.md",),
        ),
        TaskSpec(
            "16",
            "Writer",
            "生成第06章并渲染完整报告",
            ("15",),
            _input_list(
                [
                    common,
                    _skill_file(skill_dir, "prompts/06-决策建议.md"),
                    _skill_file(skill_dir, "prompts/HTML展示规范.md"),
                    "report/chapters/01.md",
                    "report/chapters/02.md",
                    "report/chapters/03.md",
                    "report/chapters/04.md",
                    "report/chapters/05.md",
                ]
            )
            + "，写入`report/chapters/06.md`；随后使用Bash执行"
            + f'`python "{_skill_file(skill_dir, "scripts/workflow.py")}" '
            "render --run-dir report`。完成前检查`report/report.md`"
            "和`report/report.html`均存在且非空。",
            ("report/chapters/06.md", "report/report.md", "report/report.html"),
        ),
    ]


def _topic_specs(index03, index05, skill_dir):
    specs = []
    common = _skill_file(skill_dir, "prompts/00-通用规则.md")
    prompt03 = _skill_file(skill_dir, "prompts/03-用户洞察.md")
    prompt05 = _skill_file(skill_dir, "prompts/05-话术质量.md")
    for offset, item in enumerate(index03, 2):
        filename = item["文件"]
        topic = item.get("专题", f"专题{offset - 1}")
        specs.append(
            TaskSpec(
                str(offset),
                "ConversationWorker",
                f"分析第03章专题{offset - 1}",
                ("1",),
                _input_list(
                    [
                        common,
                        prompt03,
                        f"report/prepared/03-用户洞察/{filename}",
                    ]
                )
                + f"，只分析专题“{topic}”，按03章专题JSON格式写入"
                f"`report/analysis/03/{filename}`。",
                (f"report/analysis/03/{filename}",),
            )
        )
    for offset, item in enumerate(index05, 9):
        filename = item["文件"]
        topic = item.get("专题", f"专题{offset - 8}")
        specs.append(
            TaskSpec(
                str(offset),
                "ConversationWorker",
                f"分析第05章专题{offset - 8}",
                ("8",),
                _input_list(
                    [
                        common,
                        prompt05,
                        f"report/prepared/05-话术分析/{filename}",
                    ]
                )
                + f"，只分析专题“{topic}”，按05章专题JSON格式写入"
                f"`report/analysis/05/{filename}`。",
                (f"report/analysis/05/{filename}",),
            )
        )
    return specs


def build_fixed_tasks(index03, index05, skill_dir):
    """Build all tasks and both sides of every dependency before mutation."""
    specs = sorted(
        [
            *_static_specs(skill_dir, index03, index05),
            *_topic_specs(index03, index05, skill_dir),
        ],
        key=lambda item: int(item.id),
    )
    if [spec.id for spec in specs] != [str(value) for value in range(1, 17)]:
        raise ValueError("固定任务必须是1—16且无重复")
    blocks = {spec.id: [] for spec in specs}
    for spec in specs:
        for dependency in spec.blocked_by:
            if dependency not in blocks:
                raise ValueError(f"任务{spec.id}依赖不存在的任务{dependency}")
            blocks[dependency].append(spec.id)
    return [
        Task(
            id=spec.id,
            subject=spec.subject,
            description=spec.description,
            metadata={
                "plan_version": PLAN_VERSION,
                "planned_owner": spec.owner,
                "outputs": list(spec.outputs),
                "sql_analysis_timing": "chapter_task",
            },
            state="pending",
            owner=None,
            blocked_by=list(spec.blocked_by),
            blocks=blocks[spec.id],
        )
        for spec in specs
    ]


def initialize_fixed_tasks(state: AgentState, index03, index05, skill_dir):
    """Initialize once; never append to, replace, or repair an existing plan."""
    existing = state.tasks_context.tasks
    if existing:
        versions = {task.metadata.get("plan_version") for task in existing}
        valid = (
            len(existing) == 16
            and [task.id for task in existing] == [str(value) for value in range(1, 17)]
            and len(versions) == 1
            and versions <= COMPATIBLE_PLAN_VERSIONS
        )
        if not valid:
            raise TaskPlanConflict("会话已存在非宿主固定计划任务，拒绝重建或追加")
        return False
    state.tasks_context.tasks = build_fixed_tasks(index03, index05, skill_dir)
    return True
