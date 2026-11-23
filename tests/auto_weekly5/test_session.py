"""app5 原生 session/workspace 装配的离线测试。"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from agentscope.app.storage import SessionConfig
from agentscope.state import AgentState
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
            "AUTO_WEEKLY2_START_DATE": "2026-11-02",
            "AUTO_WEEKLY2_END_DATE": "2026-11-09",
            "AUTO_WEEKLY2_ACCOUNT_ID": "account",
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

