"""Embedding 网关兼容和采集前阻断的离线回归，不访问内网。"""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from apps.auto_weekly.agents.call_retrieval import OpenAIEmbedding
from apps.auto_weekly.agents.preflight import probe_embedding


class EmbeddingTest(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_float_order_and_missing_indexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / '.env'
            env.write_text('EMBEDDING_API_KEY=offline\nEMBEDDING_BASE_URL=https://example.invalid/openapi/v1/embeddings/\nEMBEDDING_MODEL=BAAI/bge-m3\n')
            adapter = OpenAIEmbedding(env)
            try:
                self.assertEqual(str(adapter.client.base_url), 'https://example.invalid/openapi/v1/')
                create = AsyncMock(return_value=SimpleNamespace(data=[SimpleNamespace(index=1, embedding=[2., 1.]), SimpleNamespace(index=0, embedding=[1., 2.])]))
                adapter.client.embeddings.create = create
                self.assertEqual(await adapter.embed(['甲', '乙']), [[1., 2.], [2., 1.]])
                self.assertEqual(create.call_args.kwargs['encoding_format'], 'float')
                # 网关无 index 时逐条请求，不能猜测批量顺序。
                create.side_effect = [
                    SimpleNamespace(data=[SimpleNamespace(index=None, embedding=[9., 9.]), SimpleNamespace(index=None, embedding=[8., 8.])]),
                    SimpleNamespace(data=[SimpleNamespace(index=None, embedding=[1., 2.])]),
                    SimpleNamespace(data=[SimpleNamespace(index=None, embedding=[2., 1.])]),
                ]
                self.assertEqual(await adapter.embed(['甲', '乙']), [[1., 2.], [2., 1.]])
                self.assertEqual([c.kwargs['input'] for c in create.call_args_list[-2:]], [['甲'], ['乙']])
                create.side_effect = None
                create.return_value = SimpleNamespace(data=[SimpleNamespace(index=0, embedding=[1., 2.]), SimpleNamespace(index=None, embedding=[2., 1.])])
                with self.assertRaisesRegex(ValueError, '索引'):
                    await adapter.embed(['甲', '乙'])
                create.return_value = SimpleNamespace(data=[])
                with self.assertRaisesRegex(ValueError, '数量'):
                    await adapter.embed(['甲'])
            finally:
                await adapter.close()

    async def test_probe_validates_dimension_and_always_closes(self):
        for batch, fails in (([[1., 2.], [2., 1.]], False), ([[1.], [2.]], True), ([[0., 0.], [2., 1.]], True)):
            adapter = SimpleNamespace(
                identity={'model': 'test', 'base_url': 'https://example.invalid/v1', 'dimensions': None},
                dimensions=None, embed=AsyncMock(side_effect=[[[1., 2.]], batch]), close=AsyncMock(),
            )
            with patch('apps.auto_weekly.agents.preflight.OpenAIEmbedding', return_value=adapter):
                if fails:
                    with self.assertRaises(ValueError):
                        await probe_embedding('unused')
                else:
                    result = await probe_embedding('unused')
                    self.assertEqual(result['actual_dimensions'], 2)
                    self.assertTrue(result['batch'])
                    self.assertNotIn('embedding', json.dumps(result))
            adapter.close.assert_awaited_once()


class ShellTest(unittest.TestCase):
    def test_embedding_failure_stops_before_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / 'scripts/auto_weekly'
            directory.mkdir(parents=True)
            script = directory / 'run.sh'
            script.write_text(Path('scripts/auto_weekly/run.sh').read_text())
            python = root / '.venv/bin/python'
            python.parent.mkdir(parents=True)
            python.write_text('#!/bin/bash\nprintf "%s\\n" "$@" >> "'+str(root / 'args.txt')+'"\nfor arg in "$@"; do [[ "$arg" != --embedding ]] || exit 9; done\nexit 0\n')
            python.chmod(0o700)
            result = subprocess.run(['bash', str(script), '--tenant-id', 'test', '--start', '2026-10-26', '--end', '2026-11-02', '--env-file', str(root / 'custom.env')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 9)
            args = (root / 'args.txt').read_text()
            self.assertIn('--embedding', args)
            self.assertEqual(args.count('custom.env'), 2)
            self.assertNotIn('snapshot', args)
            self.assertIn('embedding_preflight.log', result.stderr)
