"""白名单构建无环境文件、无第三方依赖的公司智能体发布包。"""

import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "skills/auto-weekly-report"
DEST = ROOT / "dist/auto-weekly-report.zip"


def main():
    runtime = SOURCE / "runtime"
    runtime.mkdir(exist_ok=True)
    (runtime / "__init__.py").write_text("", encoding="utf-8")
    for folder in ("preprocessing", "resources"):
        (runtime / folder).mkdir(exist_ok=True)
    for p in (ROOT / "apps/auto_weekly2/preprocessing").glob("*.py"):
        shutil.copyfile(p, runtime / "preprocessing" / p.name)
    shutil.copyfile(
        ROOT / "apps/auto_weekly2/resources/topic_routes.json",
        runtime / "resources/topic_routes.json",
    )
    (SOURCE / "sql").mkdir(exist_ok=True)
    for p in (ROOT / "apps/auto_weekly2/resources/sql/stages").glob("*.sql"):
        shutil.copyfile(p, SOURCE / "sql" / p.name)
    (SOURCE / "prompts").mkdir(exist_ok=True)
    for p in (ROOT / "apps/auto_weekly2/resources/prompts").glob("*.md"):
        if p.name == "使用说明.md":
            continue
        text = p.read_text(encoding="utf-8")
        if p.name == "HTML展示规范.md":
            text = text[text.index("## 2.") :]
            text = (
                "# HTML展示规范\n\n发布包使用固定标准库渲染器；支持基础统计组件与完整正文，不猜测行动卡或风险等级。\n\n"
                + text
            )
        (SOURCE / "prompts" / p.name).write_text(text, encoding="utf-8")
    files = [SOURCE / "SKILL.md", SOURCE / "README.md", SOURCE / "config.py"]
    for folder, pattern in [
        ("scripts", "*.py"),
        ("references", "*.md"),
        ("sql", "*.sql"),
        ("prompts", "*.md"),
        ("runtime", "*.py"),
        ("runtime/preprocessing", "*.py"),
        ("runtime/resources", "*.json"),
    ]:
        files += sorted((SOURCE / folder).glob(pattern))
    DEST.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(DEST, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, Path("auto-weekly-report") / p.relative_to(SOURCE))
    print(DEST, len(files), "files")


if __name__ == "__main__":
    main()
