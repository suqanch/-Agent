"""准备 Qwen 分词器；仅下载 tokenizer.json，不下载模型权重。"""
from pathlib import Path
import hashlib
import json
import shutil
import os
import httpx
from huggingface_hub import set_client_factory
from huggingface_hub import hf_hub_download

if __name__ == "__main__":
    # httpx 不原生支持 socks5；优先使用用户指定的 HTTP 代理。
    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    if proxy:
        set_client_factory(lambda: httpx.Client(proxy=proxy, trust_env=False, follow_redirects=True))
    target = Path(__file__).resolve().parents[2] / "tmp/auto_weekly_tokenizer"
    target.mkdir(parents=True, exist_ok=True)
    source = Path(hf_hub_download("Qwen/Qwen3-235B-A22B", "tokenizer.json", cache_dir=str(target / "cache")))
    shutil.copyfile(source, target / "tokenizer.json")
    (target / "source.json").write_text(json.dumps(dict(source="Qwen/Qwen3-235B-A22B", revision=source.parent.name, sha256=hashlib.sha256(source.read_bytes()).hexdigest())))
    print(target / "tokenizer.json")
