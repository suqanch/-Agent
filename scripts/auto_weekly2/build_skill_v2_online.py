"""独立打包online Skill及离线图表脚本，不覆盖其他版本或SQL。"""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "skills/auto-weekly-report-v2-online"
DEST = ROOT / "dist/auto-weekly-report-v2-online.zip"


def main():
    DEST.parent.mkdir(exist_ok=True)
    files = sorted(
        p
        for p in SOURCE.rglob("*")
        if p.is_file()
        and p.suffix
        in (".py", ".md", ".json", ".sql", ".html", ".css", ".js", ".txt")
        and "__pycache__" not in p.parts
        and "runs" not in p.relative_to(SOURCE).parts
    )
    with ZipFile(DEST, "w", ZIP_DEFLATED) as archive:
        for p in files:
            archive.write(p, Path(SOURCE.name) / p.relative_to(SOURCE))
    print(DEST, len(files), "files")


if __name__ == "__main__":
    main()
