"""统计 SSH 传输的离线验证。"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from apps.auto_weekly3.records import Records
from apps.auto_weekly3.statistics import MARKER, collect_statistics


class StatisticsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.records = Records(self.root, secrets=["secret"])
        self.values = {
            "SSH_HOST": "offline.invalid",
            "SSH_USER": "tester",
            "SSH_KEY_PATH": "/offline/key",
        }
        self.request = '{"accountId":"quote \\" 中文"}'

    async def invoke(self, source="overview"):
        return await collect_statistics(
            self.values, self.records, self.request, source, self.root / "raw"
        )

    async def test_both_sources_stdin_banner_and_reuse(self):
        body = b'{"code":0,"data":[]}'
        for source in ("overview", "labelValueStats"):
            proc = SimpleNamespace(
                returncode=0,
                communicate=AsyncMock(
                    return_value=(body + MARKER + b"200", b"Warning banner")
                ),
            )
            with patch(
                "asyncio.create_subprocess_exec", AsyncMock(return_value=proc)
            ) as spawn:
                result = await self.invoke(source)
            self.assertEqual(Path(result["path"]).read_bytes(), body)
            proc.communicate.assert_awaited_once_with(self.request.encode())
            command = spawn.call_args.args
            self.assertEqual(command[0], "ssh")
            self.assertIn("@offline.invalid", command[-2])
            self.assertIn(source, command[-1])
            self.assertNotIn(self.request, command[-1])
            with patch("asyncio.create_subprocess_exec", side_effect=AssertionError):
                self.assertTrue((await self.invoke(source))["reused"])

    async def test_failure_stages_preserve_body_and_redact(self):
        for code, out, stage in (
            (255, b"", "ssh"),
            (7, MARKER + b"000", "curl"),
            (0, b"server error" + MARKER + b"500", "http"),
            (0, b"bad json" + MARKER + b"200", "json"),
        ):
            proc = SimpleNamespace(
                returncode=code,
                communicate=AsyncMock(return_value=(out, b"secret diagnostic")),
            )
            with (
                patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)),
                self.assertRaisesRegex(RuntimeError, stage) as error,
            ):
                await self.invoke()
            self.assertNotIn("secret", str(error.exception))
            self.assertFalse((self.root / "raw/overview/response.json").exists())
            entry = json.loads(self.records.path.read_text().splitlines()[-1])
            self.assertEqual(entry["stage"], stage)
        self.assertTrue(list((self.root / "raw/overview").glob("failed-*.txt")))

    async def test_cancel_and_timeout_reap_process(self):
        for error in (asyncio.CancelledError(), TimeoutError()):
            proc = SimpleNamespace(
                returncode=None, communicate=AsyncMock(side_effect=[error, (b"", b"")])
            )

            def kill(proc=proc):
                proc.returncode = -9

            proc.kill = kill
            with (
                patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)),
                self.assertRaises(
                    asyncio.CancelledError
                    if isinstance(error, asyncio.CancelledError)
                    else RuntimeError
                ),
            ):
                await self.invoke()
            self.assertEqual(proc.returncode, -9)
            self.assertEqual(proc.communicate.await_count, 2)
