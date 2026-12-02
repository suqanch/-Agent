"""V3 的章节级 Markdown→HTML 与最终报告构建器。"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from runtime.charts.spec import load_and_resolve
from runtime.files import read_json, write_json
from runtime.report_contract import parse_chart_blocks, replace_chart_blocks


class HtmlBuildError(RuntimeError):
    """HTML 构建未产生可发布结果。"""


def _baoyu_dir():
    configured = os.environ.get("BAOYU_MARKDOWN_TO_HTML_DIR")
    candidates = [Path(configured).expanduser()] if configured else []
    candidates.extend([ROOT.parent / "baoyu-markdown-to-html"])
    for candidate in candidates:
        if (candidate / "scripts/main.ts").is_file():
            return candidate.resolve()
    raise HtmlBuildError(
        "缺少同级 baoyu-markdown-to-html Skill；也可设置 BAOYU_MARKDOWN_TO_HTML_DIR"
    )


def _javascript_runtime():
    configured = os.environ.get("AUTO_WEEKLY3_JS_RUNTIME")
    if configured:
        path = shutil.which(configured) or configured
        return str(path)
    for name in ("bun", "node"):
        path = shutil.which(name)
        if path:
            return path
    raise HtmlBuildError("未找到 bun 或 node，无法运行 HTML Skill")


def _atomic_text(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def _frontmatter(markdown, title):
    if markdown.lstrip().startswith("---\n"):
        return markdown
    safe_title = title.replace('"', "'")
    return (
        "---\n"
        f'title: "{safe_title}"\n'
        'description: "中国联通汽车行业营销周报"\n'
        "---\n\n" + markdown
    )


def _run_baoyu(markdown, title):
    skill = _baoyu_dir()
    if not (skill / "scripts/node_modules/baoyu-md").is_dir():
        raise HtmlBuildError(
            f"{skill}/scripts/node_modules/baoyu-md 不存在；"
            "请先为 baoyu-markdown-to-html 安装离线依赖"
        )
    with tempfile.TemporaryDirectory(prefix="weekly-v3-") as folder:
        source = Path(folder) / "source.md"
        source.write_text(_frontmatter(markdown, title), encoding="utf-8")
        command = [
            _javascript_runtime(),
            str(skill / "scripts/main.ts"),
            str(source),
            "--theme",
            "simple",
            "--keep-title",
            "--no-mermaid",
            "--title",
            title,
        ]
        completed = subprocess.run(
            command,
            cwd=skill / "scripts",
            text=True,
            capture_output=True,
            check=False,
        )
        if completed.returncode:
            detail = (completed.stderr or completed.stdout).strip()[-2000:]
            raise HtmlBuildError(f"baoyu-markdown-to-html 失败：{detail}")
        generated = source.with_suffix(".html")
        if not generated.is_file():
            raise HtmlBuildError("baoyu-markdown-to-html 未生成 HTML")
        return generated.read_text(encoding="utf-8")


def _extract_document(document):
    head = re.search(r"<head[^>]*>(.*?)</head>", document, re.IGNORECASE | re.DOTALL)
    body = re.search(r"<body[^>]*>(.*?)</body>", document, re.IGNORECASE | re.DOTALL)
    if not head or not body:
        raise HtmlBuildError("HTML Skill 输出不是完整 HTML 文档")
    baoyu_head = re.sub(
        r"<title>.*?</title>", "", head.group(1), flags=re.IGNORECASE | re.DOTALL
    )
    return baoyu_head, body.group(1)


def _asset_text(relative):
    return (ROOT / "assets" / relative).read_text(encoding="utf-8")


def _shell(document, title, final):
    baoyu_head, baoyu_body = _extract_document(document)
    template = _asset_text(
        "templates/report-shell.html" if final else "templates/chapter-shell.html"
    )
    styles = "\n".join(
        f'<style data-v3-asset="{name}">{_asset_text("css/" + name)}</style>'
        for name in ("report.css", "charts.css")
    )
    scripts = "\n".join(
        [
            '<script data-v3-asset="chart.js">'
            + _asset_text("vendor/chart-4.4.1.umd.min.js")
            + "</script>",
            '<script data-v3-asset="chart-runtime.js">'
            + _asset_text("js/chart-runtime.js")
            + "</script>",
            '<script data-v3-asset="report-interactions.js">'
            + _asset_text("js/report-interactions.js")
            + "</script>",
        ]
    )
    values = {
        "title": html.escape(title),
        "baoyu_head": baoyu_head,
        "baoyu_body": baoyu_body,
        "styles": styles,
        "scripts": scripts,
    }
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    if re.search(r"{{[a-z_]+}}", template):
        raise HtmlBuildError("HTML 模板存在未填充变量")
    return template


def _build_markdown(run, source, output, title, final=False):
    markdown = Path(source).read_text(encoding="utf-8")
    specs = parse_chart_blocks(markdown)
    resolved = load_and_resolve(run, specs) if specs else []
    transformed = replace_chart_blocks(markdown, resolved)
    converted = _run_baoyu(transformed, title)
    result = _shell(converted, title, final)
    _atomic_text(output, result)
    return {"source": str(source), "output": str(output), "charts": len(resolved)}


def build_chapter(run, chapter):
    chapter = Path(chapter)
    if not chapter.is_absolute():
        chapter = run / chapter
    if not chapter.is_file() or chapter.parent != run / "chapters":
        raise HtmlBuildError("章节必须是 run/chapters 下的 Markdown 文件")
    output = run / "html/chapters" / (chapter.stem + ".html")
    title = f"周报章节 {chapter.stem}"
    return _build_markdown(run, chapter, output, title)


def build_report(run):
    chapters = sorted((run / "chapters").glob("[0-9][0-9].md"))
    stems = [path.stem for path in chapters]
    if stems != [f"{value:02}" for value in range(1, 7)]:
        raise HtmlBuildError(f"最终报告需要 01.md—06.md，当前为 {stems}")
    combined = "\n\n".join(
        path.read_text(encoding="utf-8").strip() for path in chapters
    )
    report_md = run / "report.md"
    report_html = run / "report.html"
    with tempfile.TemporaryDirectory(prefix="weekly-v3-report-") as folder:
        temporary_md = Path(folder) / "report.md"
        temporary_html = Path(folder) / "report.html"
        temporary_md.write_text(combined + "\n", encoding="utf-8")
        result = _build_markdown(
            run,
            temporary_md,
            temporary_html,
            "汽车行业营销周报",
            True,
        )
        built_html = temporary_html.read_text(encoding="utf-8")
    _atomic_text(report_md, combined + "\n")
    _atomic_text(report_html, built_html)
    result.update(source=str(report_md), output=str(report_html))
    state = read_json(run / "manifest.json")
    state.update(report_status="built", report_html="report.html")
    write_json(run / "manifest.json", state)
    return result


def validate_report(run):
    targets = sorted((run / "html/chapters").glob("*.html"))
    if (run / "report.html").is_file():
        targets.append(run / "report.html")
    checks = []
    for path in targets:
        content = path.read_text(encoding="utf-8")
        failures = []
        if "```chart-data" in content:
            failures.append("chart-data 泄漏到 HTML")
        if re.search(r"<(?:script|link)[^>]+https?://", content, re.IGNORECASE):
            failures.append("包含外部 CDN 依赖")
        if 'data-v3-asset="chart-runtime.js"' not in content:
            failures.append("缺少 V3 图表运行时")
        checks.append(
            {
                "path": str(path),
                "status": "failed" if failures else "passed",
                "failures": failures,
            }
        )
    result = {
        "status": "passed"
        if checks and all(c["status"] == "passed" for c in checks)
        else "failed",
        "checks": checks,
    }
    write_json(run / "html/validation.json", result)
    if result["status"] != "passed":
        raise HtmlBuildError("HTML 验证未通过")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("build-chapter", "build-report", "validate-report")
    )
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--chapter", type=Path)
    args = parser.parse_args(argv)
    run = args.run_dir.resolve()
    if args.action == "build-chapter":
        if args.chapter is None:
            parser.error("build-chapter 需要 --chapter")
        result = build_chapter(run, args.chapter)
    elif args.action == "build-report":
        result = build_report(run)
    else:
        result = validate_report(run)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
