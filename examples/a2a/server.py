# -*- coding: utf-8 -*-
"""Expose an AgentScope agent as an A2A 1.0 server.

An ``AgentExecutor`` bridges the two event models: the agent's streamed
``TextBlockDeltaEvent`` chunks are published as artifact chunks, so an A2A
client sees the reply arrive incrementally. Each A2A ``context_id`` gets its
own agent, which is what keeps the conversations independent. Run with::

    python server.py [--model deepseek-V3.2] [--port 9999]
"""
import argparse
import asyncio
import json
import os
from pathlib import Path

import uvicorn
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Part,
    Task,
    TaskState,
    TaskStatus,
)
from starlette.applications import Starlette

from agentscope.agent import Agent
from agentscope.credential import OpenAICredential
from agentscope.event import TextBlockDeltaEvent
from agentscope.message import UserMsg
from agentscope.model import OpenAIChatModel


class AgentScopeExecutor(AgentExecutor):
    """Run one AgentScope agent per A2A context."""

    def __init__(
        self,
        model: str,
        api_key: str,
        model_base_url: str,
        timeout: float = 600.0,
        max_retries: int = 2,
        extra_body: dict | None = None,
    ) -> None:
        """Remember how to build an agent for a new conversation."""
        self._model = model
        self._api_key = api_key
        self._model_base_url = model_base_url
        self._timeout = timeout
        self._max_retries = max_retries
        self._extra_body = extra_body
        self._agents: dict[str, Agent] = {}

    async def execute(
        self,
        context: RequestContext,
        event_queue: EventQueue,
    ) -> None:
        """Stream the agent's reply back as A2A artifact chunks."""
        if context.task_id is None or context.context_id is None:
            raise RuntimeError("A2A server did not assign Task/context IDs.")

        if context.context_id not in self._agents:
            self._agents[context.context_id] = Agent(
                name="Friday",
                system_prompt="You are a helpful assistant named Friday.",
                model=OpenAIChatModel(
                    credential=OpenAICredential(
                        api_key=self._api_key,
                        base_url=self._model_base_url,
                    ),
                    model=self._model,
                    stream=True,
                    max_retries=self._max_retries,
                    client_kwargs={"timeout": self._timeout, "max_retries": 0},
                    extra_body=self._extra_body,
                ),
            )
        agent = self._agents[context.context_id]

        # The Task itself must reach the client before any update to it.
        await event_queue.enqueue_event(
            Task(
                id=context.task_id,
                context_id=context.context_id,
                status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
            ),
        )
        updater = TaskUpdater(
            event_queue,
            task_id=context.task_id,
            context_id=context.context_id,
        )
        await updater.start_work()

        # One artifact per reply, streamed chunk by chunk. Each chunk is
        # held back one step so the last one can be marked as such.
        artifact_id = f"{context.task_id}-reply"
        pending, started = None, False
        async for event in agent.reply_stream(
            UserMsg(name="user", content=context.get_user_input()),
        ):
            if not isinstance(event, TextBlockDeltaEvent):
                continue
            if pending is not None:
                await updater.add_artifact(
                    [Part(text=pending)],
                    artifact_id=artifact_id,
                    append=started,
                    last_chunk=False,
                )
                started = True
            pending = event.delta

        if pending is not None:
            await updater.add_artifact(
                [Part(text=pending)],
                artifact_id=artifact_id,
                append=started,
                last_chunk=True,
            )
        await updater.complete()

    async def cancel(
        self,
        context: RequestContext,
        event_queue: EventQueue,
    ) -> None:
        """Mark the Task canceled at the client's request."""
        if context.task_id is None or context.context_id is None:
            raise RuntimeError("Cannot cancel a Task without IDs.")
        await TaskUpdater(
            event_queue,
            task_id=context.task_id,
            context_id=context.context_id,
        ).cancel()


def create_app(
    base_url: str,
    model: str,
    api_key: str,
    model_base_url: str,
    timeout: float = 600.0,
    max_retries: int = 2,
    extra_body: dict | None = None,
) -> Starlette:
    """Build the A2A 1.0 application serving the agent."""
    card = AgentCard(
        name="Friday",
        description="An AgentScope assistant exposed over A2A 1.0.",
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(
                url=base_url,
                protocol_binding="JSONRPC",
                protocol_version="1.0",
            ),
        ],
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            AgentSkill(
                id="chat",
                name="Chat",
                description="Answer questions in a multi-turn conversation.",
                tags=["chat"],
            ),
        ],
    )
    handler = DefaultRequestHandler(
        agent_executor=AgentScopeExecutor(
            model=model,
            api_key=api_key,
            model_base_url=model_base_url,
            timeout=timeout,
            max_retries=max_retries,
            extra_body=extra_body,
        ),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    return Starlette(
        routes=[
            *create_agent_card_routes(card),
            *create_jsonrpc_routes(handler, rpc_url="/"),
        ],
    )


async def main() -> None:
    """The main entry point of the server."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).with_name("model_config.json.local"),
    )
    parser.add_argument("--model", help="Configured model name or API model ID")
    parser.add_argument("--base-url", help="Override the model API endpoint")
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9999)
    args = parser.parse_args()

    config = json.loads(args.config.read_text()) if args.config.exists() else {}
    selected = args.model or os.environ.get("OPENAI_MODEL") or config.get(
        "default_model", "Qwen3-235B-A22B-Private",
    )
    settings = config.get("models", {}).get(selected, {})
    api_key = os.environ.get("OPENAI_API_KEY") or settings.get("api_key")
    if not api_key:
        raise RuntimeError(
            "Set OPENAI_API_KEY or provide api_key in --config.",
        )

    model_base_url = (
        args.base_url
        or os.environ.get("OPENAI_BASE_URL")
        or settings.get("base_url")
        or "https://openai.uniin.cn/openapi/v2"
    )
    if args.thinking and not settings.get("when_thinking_enabled"):
        parser.error("The selected model has no configured thinking options.")
    app = create_app(
        base_url=f"http://{args.host}:{args.port}",
        model=settings.get("model", selected),
        api_key=api_key,
        model_base_url=model_base_url,
        timeout=settings.get("timeout", 600.0),
        max_retries=settings.get("max_retries", 2),
        extra_body=(
            settings["when_thinking_enabled"].get("extra_body")
            if args.thinking else None
        ),
    )
    await uvicorn.Server(
        uvicorn.Config(app, host=args.host, port=args.port),
    ).serve()


if __name__ == "__main__":
    asyncio.run(main())
