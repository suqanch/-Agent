"""离线演练检索报告：真实本地 Qdrant，模拟 embedding/聊天，不访问外网。

默认使用合成数据。可从已存在的 snapshot 复制一份到预览目录进行流程验收；
不修改原 snapshot。该脚本用于验证流程与呈现，不评估模型准确度。
"""

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests/auto_weekly')]
from retrieval_report_test import OfflineEmbedding, RetrievalClient, retrieval_data
from report_test import MAPPING, write_fixture

from apps.auto_weekly.reporting.html_report import write_html_report
from apps.auto_weekly.reporting.rendering import write_report
from apps.auto_weekly.reporting.results import save_analysis
from apps.auto_weekly.reporting.weekly import run_report


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path)
    parser.add_argument('--snapshot-id')
    parser.add_argument('--preview-dir', type=Path, default=ROOT / 'tmp/auto_weekly_retrieval_preview')
    args = parser.parse_args()
    if bool(args.source_root) != bool(args.snapshot_id):
        parser.error('source-root 与 snapshot-id 必须同时提供')
    args.preview_dir.mkdir(parents=True, exist_ok=True)
    if args.source_root:
        source = args.source_root / 'snapshots' / args.snapshot_id
        target = args.preview_dir / 'snapshots' / args.snapshot_id
        if source.resolve() == target.resolve():
            parser.error('预览目录必须与来源目录分开')
        shutil.copytree(source, target, dirs_exist_ok=True)
        snapshot_id = args.snapshot_id
    else:
        snapshot_id = 'fixture'
        if not (args.preview_dir / 'snapshots' / snapshot_id).exists():
            write_fixture(args.preview_dir, retrieval_data())
    directory, status = await run_report(args.preview_dir, snapshot_id, MAPPING, args.preview_dir / 'unused',
        client_factory=lambda _: RetrievalClient(), embedding_factory=OfflineEmbedding)
    result = json.loads((directory / 'analysis.json').read_text())
    result['meta'].update(title='离线流程验收（模拟模型，不是业务结论）', validation_mode='offline_simulated')
    evidence = json.loads((directory / 'evidence.json').read_text())
    save_analysis(directory, result)
    write_report(directory, result, evidence)
    write_html_report(directory, result, evidence)
    print(json.dumps(dict(directory=str(directory), status=status, corpus=result.get('corpus'), sections=list(result.get('report_sections', {}))), ensure_ascii=False))
    if status == 'failed':
        raise SystemExit(1)


if __name__ == '__main__':
    asyncio.run(main())
