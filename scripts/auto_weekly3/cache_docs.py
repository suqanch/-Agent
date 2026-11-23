"""纯标准库＋curl：缓存整套 2.0.11 中文文档，不需要 pip 或模型。"""

import argparse
import hashlib
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
HOST = "https://docs.agentscope.io"
CATALOGUE = HOST + "/_llms/zh/agent-scope/2-0-11.txt"
PREFIX = "/zh/versions/2.0.11/"
OPENAPI = HOST + "/en/versions/2.0.11/deploy/openapi.json"


def local_path(url):
    """无版本前缀的 API 参考单独标记为官网快照。"""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "docs.agentscope.io":
        raise ValueError("只缓存官方站点")
    if parsed.path.startswith(PREFIX):
        relative = parsed.path.removeprefix(PREFIX)
    elif parsed.path.startswith("/api-reference/"):
        relative = "snapshot/" + parsed.path.lstrip("/")
    elif url == OPENAPI:
        relative = "deploy/openapi.json"
    else:
        raise ValueError("不混入其他版本")
    if ".." in PurePosixPath(relative).parts:
        raise ValueError("无效路径")
    return relative


def catalogue_pages(text):
    pages = {local_path(url): {"title": title, "url": url}
             for title, url in re.findall(r"^- \[(.*)\]\((https://docs\.agentscope\.io/[^)]+\.md)\)", text, re.MULTILINE)}
    if not any(name.endswith("configure-agent.md") for name in pages):
        raise ValueError("目录缺少配置页，不替换现有目录")
    pages[local_path(OPENAPI)] = {"title": "2.0.11 OpenAPI JSON", "url": OPENAPI}
    return pages


def fetch(url):
    result = subprocess.run(
        ["curl", "--silent", "--show-error", "--fail", "--location", "--globoff",
         "--max-time", "45", "--retry", "2", "--retry-delay", "1",
         "--proxy", "http://127.0.0.1:7897", "--noproxy", "", quote(url, safe=":/%?=&")],
        check=True, capture_output=True,
    )
    return result.stdout


def validate(body, name):
    if name.endswith(".json"):
        if "openapi" not in json.loads(body):
            raise ValueError("不是 OpenAPI 文档")
    elif len(body) < 100 or b"\n#" not in body or body.lstrip().lower().startswith((b"<!doctype", b"<html")):
        raise ValueError("没有返回完整 Markdown，不覆盖旧文件")


def write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(body)
    temp.replace(path)


def save_index(folder, sources):
    write(folder / "sources.json", (json.dumps(sources, ensure_ascii=False, indent=2) + "\n").encode())
    complete = sum(row.get("status") == "cached" for row in sources.values())
    lines = ["# AgentScope Python 2.0.11 本地文档", "",
             f"官方中文目录及其关联参考：已缓存 {complete}/{len(sources)} 个文件。", "",
             "直接读取或搜索这些 Markdown，无需安装依赖。`python scripts/auto_weekly3/cache_docs.py --download` "
             "只补缺页；`--refresh` 显式刷新全部。正常运行不会联网。", "",
             "`snapshot/api-reference/` 是目录引用的无版本前缀 API 页面，可能随官网更新，"
             "仅代表下载时间点快照；固定版本 OpenAPI 保存于 `deploy/openapi.json`。", "",
             "`sources.json` 保存每页来源、获取时间、SHA-256 与状态；`catalogue.txt` 保存官方目录。", ""]
    for name, row in sorted(sources.items()):
        label = row.get("title", name)
        lines.append(f"- [{label}]({quote(name)})" if row.get("status") == "cached" else f"- 缺页：{label}（{name}）")
    write(folder / "README.md", ("\n".join(lines) + "\n").encode())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--download", action="store_true", help="只补缺页和校验不一致的文件")
    modes.add_argument("--refresh", action="store_true", help="刷新目录及全部页面")
    args = parser.parse_args(argv)
    folder = ROOT / "docs/agentscope/2.0.11"
    if not (args.download or args.refresh):
        print(folder)
        print((folder / "README.md").read_text(encoding="utf-8") if (folder / "README.md").exists() else "尚未下载")
        return
    folder.mkdir(parents=True, exist_ok=True)
    catalogue = folder / "catalogue.txt"
    if args.refresh or not catalogue.exists():
        body = fetch(CATALOGUE)
        catalogue_pages(body.decode())
        write(catalogue, body)
    pages = catalogue_pages(catalogue.read_text(encoding="utf-8"))
    old = json.loads((folder / "sources.json").read_text()) if (folder / "sources.json").exists() else {}
    # 迁移最初的两页缓存，避免重复下载。
    for previous, name in (("configure-agent.md", "building-blocks/agent/configure-agent.md"),
                           ("console.md", "building-blocks/console.md")):
        source, target = folder / previous, folder / name
        if source.exists() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            source.replace(target)
            old[name] = {**old.get(previous, {}), "status": "cached"}
    sources, pending = {}, []
    for name, page in pages.items():
        cached, path = old.get(name, {}), folder / name
        sources[name] = {**cached, **page}
        if not args.refresh and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == cached.get("sha256"):
            sources[name]["status"] = "cached"
        else:
            pending.append(name)
            sources[name]["status"] = "pending"
    save_index(folder, sources)

    def download(name):
        body = fetch(pages[name]["url"])
        validate(body, name)
        write(folder / name, body)
        return {**pages[name], "fetched_at": datetime.now(UTC).isoformat(),
                "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body), "status": "cached"}

    errors = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(download, name): name for name in pending}
        for number, future in enumerate(as_completed(futures), 1):
            name = futures[future]
            try:
                sources[name] = future.result()
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                sources[name].update(status="failed", error=str(exc))
                errors.append(name)
            save_index(folder, sources)
            if number % 20 == 0 or number == len(pending):
                print(f"下载 {number}/{len(pending)}；失败 {len(errors)}", flush=True)
    print(f"缓存：{folder}；成功 {len(pages) - len(errors)}/{len(pages)}", flush=True)
    if errors:
        raise SystemExit("缺页已记录，再次 --download 只补缺页")


if __name__ == "__main__":
    main()
