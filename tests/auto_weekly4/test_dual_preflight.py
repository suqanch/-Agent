"""离线检查两个模型预检均执行，任一失败都不能通过。"""

import unittest
from unittest.mock import AsyncMock, patch

from apps.auto_weekly4.preflight import probe_both


class DualPreflightTests(unittest.IsolatedAsyncioTestCase):
    async def test_both_checked_even_if_work_fails(self):
        for work_status, compression_status, expected in (
            ("success", "passed", "success"),
            ("failed", "passed", "failed"),
            ("success", "failed", "failed"),
        ):
            with (
                self.subTest(work=work_status, compression=compression_status), patch(
                    "apps.auto_weekly4.preflight.probe",
                    AsyncMock(return_value={"status": work_status}),
                ),
                patch(
                    "apps.auto_weekly4.preflight.probe_compression",
                    AsyncMock(return_value={"status": compression_status}),
                ) as compression,
            ):
                result = await probe_both(object())
                self.assertEqual(result["status"], expected)
                compression.assert_awaited_once()
                self.assertEqual(set(result["models"]), {"work", "compression"})
