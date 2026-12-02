"""app5 原生 session/workspace 装配的离线测试。"""

import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from agentscope.app.storage import SessionConfig
from agentscope.event import UserInterruptEvent
from agentscope.state import AgentState
from apps.auto_weekly5.observability import session_logging
from apps.auto_weekly5.session import (
    SessionContext,
    SessionNotFound,
    SessionPersistenceMiddleware,
    open_or_create_session,
)


def settings(output):
    return SimpleNamespace(
        output=output,
        user_id="user",
        agent_id="weekly",
        session_name_template="{start}~{end}:{account_id}",
        scope={
            "AUTO_WEEKLY3_START_DATE": "2026-11-02",
            "AUTO_WEEKLY3_END_DATE": "2026-11-09",
            "AUTO_WEEKLY3_ACCOUNT_ID": "account",
        },
    )


class FakeStorage:
    def __init__(self, record=None):
        self.record = record
        self.created = None

    async def get_session(self, user_id, agent_id, session_id):
        return self.record

    async def upsert_session(
        self, user_id, agent_id, config, state, session_id
    ):
        self.created = (user_id, agent_id, config, state, session_id)


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def test_session_logging_captures_agentscope_logger(self):
        with tempfile.TemporaryDirectory() as folder:
            config = SimpleNamespace(log_file="logs/run.log", log_level="INFO")
            official = logging.getLogger("as")
            previous_propagate = official.propagate
            official.propagate = False
            try:
                with session_logging(config, folder) as path:
                    official.info("compression-log-probe")
            finally:
                official.propagate = previous_propagate

            self.assertIn(
                "INFO as compression-log-probe",
                path.read_text(encoding="utf-8"),
            )

    async def test_new_session_uses_same_id_for_state_workspace_and_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            storage = FakeStorage()
            session = await open_or_create_session(
                storage,
                settings(output),
            )

            self.assertIsInstance(session, SessionContext)
            self.assertFalse(session.resumed)
            self.assertEqual(session.state.session_id, session.session_id)
            self.assertEqual(session.workdir, output / session.session_id)
            self.assertTrue(session.workdir.is_dir())
            config = storage.created[2]
            self.assertEqual(config.workspace_id, session.session_id)
            self.assertEqual(config.cwd, str(session.workdir))

    async def test_resume_reuses_record_and_ensures_workdir_exists(self):
        with tempfile.TemporaryDirectory() as folder:
            workdir = Path(folder) / "missing-until-resume"
            state = AgentState(session_id="existing")
            record = SimpleNamespace(
                config=SessionConfig(
                    workspace_id="existing",
                    cwd=str(workdir),
                    name="existing",
                ),
                state=state,
            )
            session = await open_or_create_session(
                FakeStorage(record),
                settings(Path(folder)),
                "existing",
            )

            self.assertTrue(session.resumed)
            self.assertIs(session.state, state)
            self.assertEqual(session.workdir, workdir)
            self.assertTrue(workdir.is_dir())

    async def test_missing_session_is_explicit(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            self.assertRaises(SessionNotFound),
        ):
            await open_or_create_session(
                FakeStorage(),
                settings(Path(folder)),
                "missing",
            )

    async def test_persistence_writes_only_the_given_agent_state(self):
        storage = SimpleNamespace(update_session_state=AsyncMock())
        middleware = SessionPersistenceMiddleware(
            storage,
            "session",
            "user",
            "weekly",
        )
        agent = SimpleNamespace(state=AgentState(session_id="session"))
        await middleware.save(agent)
        storage.update_session_state.assert_awaited_once_with(
            user_id="user",
            agent_id="weekly",
            session_id="session",
            state=agent.state,
        )

    async def test_interrupt_cleanup_logs_started_and_completed_after_save(self):
        storage = SimpleNamespace(update_session_state=AsyncMock())
        middleware = SessionPersistenceMiddleware(
            storage,
            "session",
            "user",
            "weekly",
        )
        tool = SimpleNamespace(id="call-1", name="TeamAssign")
        state = SimpleNamespace(reply_id="reply", pending=[tool])
        state.get_awaiting_tool_calls = lambda _name: state.pending
        agent = SimpleNamespace(name="weekly", state=state)

        async def next_handler(**_kwargs):
            state.pending = []
            yield "event"

        with self.assertLogs("apps.auto_weekly5.events", level="INFO") as logs:
            events = [
                event
                async for event in middleware.on_reply(
                    agent,
                    {"inputs": UserInterruptEvent(reply_id="reply")},
                    next_handler,
                )
            ]

        self.assertEqual(events, ["event"])
        self.assertIn("interrupt_cleanup_started", logs.output[0])
        self.assertIn("pending_tools=TeamAssign", logs.output[0])
        self.assertIn("pending_tool_call_ids=call-1", logs.output[0])
        self.assertIn("interrupt_cleanup_completed", logs.output[1])
        self.assertIn("persisted=true", logs.output[1])
        storage.update_session_state.assert_awaited_once()

    async def test_interrupt_cleanup_logs_failed_without_masking_error(self):
        storage = SimpleNamespace(update_session_state=AsyncMock())
        middleware = SessionPersistenceMiddleware(
            storage,
            "session",
            "user",
            "weekly",
        )
        state = SimpleNamespace(reply_id="reply", pending=[])
        state.get_awaiting_tool_calls = lambda _name: state.pending
        agent = SimpleNamespace(name="weekly", state=state)

        async def next_handler(**_kwargs):
            if False:
                yield None
            raise RuntimeError("cleanup failed")

        with (
            self.assertLogs("apps.auto_weekly5.events", level="INFO") as logs,
            self.assertRaisesRegex(RuntimeError, "cleanup failed"),
        ):
            async for _ in middleware.on_reply(
                agent,
                {"inputs": UserInterruptEvent(reply_id="reply")},
                next_handler,
            ):
                pass

        self.assertIn("interrupt_cleanup_started", logs.output[0])
        self.assertIn("interrupt_cleanup_failed", logs.output[1])
        self.assertIn("persisted=true", logs.output[1])
        self.assertIn("error_type=RuntimeError", logs.output[1])

