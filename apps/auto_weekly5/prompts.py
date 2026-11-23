"""从Markdown读取Leader和成员prompt。"""

import json
from pathlib import Path

PROMPT_DIR = Path(__file__).with_name("prompts")
ROLE_PROMPTS = {
    "DataWorker": "data-worker.md",
    "ConversationWorker": "conversation-worker.md",
    "Writer": "writer.md",
}


def load_prompt(name):
    """读取app5角色prompt；prompt正文不内嵌在Python中。"""
    return (PROMPT_DIR / name).read_text(encoding="utf-8").strip()


WEEKLY_WORKSPACE_INSTRUCTIONS = load_prompt("workspace.md")


def leader_prompt(settings, skill):
    """填入当前scope和Skill信息，保留Leader的按需回查能力。"""
    return (
        load_prompt("leader.md")
        .replace("{{scope}}", json.dumps(settings.scope, ensure_ascii=False))
        .replace("{{skill}}", str(skill.name))
        .replace("{{skill_dir}}", str(skill.dir))
    )


def worker_prompt(member, skill_dir, workdir):
    """注入明确路径；具体输入仍只由TeamAssign任务列出。"""
    return (
        load_prompt(ROLE_PROMPTS[member])
        .replace("{{skill_dir}}", str(skill_dir))
        .replace("{{workdir}}", str(workdir))
    )
