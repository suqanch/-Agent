"""以实际模型、流式设置和结构化输出测试服务；失败阻止数据库采集。"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from apps.auto_weekly.agents.call_retrieval import OpenAIEmbedding, validate_vectors
from apps.auto_weekly.agents.client import load_model_config
from apps.auto_weekly.common.errors import error_record, model_error_details
from apps.auto_weekly.common.paths import PROJECT_ROOT


class ProbeResult(BaseModel):
    status: Literal["ok"]


async def probe(env_file, timeout=60):
    from agentscope.agent import Agent, ReActConfig
    from agentscope.credential import OpenAICredential
    from agentscope.message import UserMsg
    from agentscope.model import OpenAIChatModel

    config = load_model_config(env_file)
    model = OpenAIChatModel(
        credential=OpenAICredential(
            api_key=config["api_key"], base_url=config["base_url"]
        ),
        model=config["model"],
        stream=config["stream"],
        max_retries=0,
        client_kwargs={"timeout": timeout, "max_retries": 0},
    )
    primary_error = None
    try:
        async with asyncio.timeout(timeout):
            agent = Agent(
                name="模型预检",
                model=model,
                system_prompt="使用结构化输出返回 status=ok。",
                react_config=ReActConfig(max_iters=2),
            )
            reply = await agent.reply(
                UserMsg(name="user", content="模型连通性测试，仅返回 ok。"),
                structured_schema=ProbeResult,
            )
            if reply.finished_reason != "completed":
                raise RuntimeError("模型预检未完成结构化输出")
            ProbeResult.model_validate(reply.structured_output)
        return dict(status="success", model=config["model"], stream=config["stream"])
    except Exception as exc:
        primary_error = exc
        details = model_error_details(exc, [config["api_key"]])
        if details:
            setattr(exc, "safe_model_error", details)
        raise
    finally:
        try:
            await asyncio.wait_for(model.client.close(), 10)
        except Exception:
            if primary_error is None:
                raise


async def probe_embedding(env_file, timeout=60):
    """复用生产适配器测试单条及批量向量，不保存正文、向量或密钥。"""
    embedding = OpenAIEmbedding(env_file)
    primary_error = None
    try:
        async with asyncio.timeout(timeout):
            single = await embedding.embed(["他强任他强，清风拂山岗。"])
            dimensions = validate_vectors(single, 1, embedding.dimensions)
            batch = await embedding.embed(
                ["汽车销售通话连通测试。", "客户咨询车辆配置。"]
            )
            validate_vectors(batch, 2, dimensions)
        return dict(
            status="success",
            **embedding.identity,
            actual_dimensions=dimensions,
            encoding_format="float",
            single=True,
            batch=True,
        )
    except Exception as exc:
        primary_error = exc
        raise
    finally:
        try:
            await asyncio.wait_for(embedding.close(), 10)
        except Exception:
            if primary_error is None:
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=PROJECT_ROOT / ".env")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--embedding", action="store_true", help="测试 embedding 单条及批量请求"
    )
    args = parser.parse_args()
    name = "embedding_preflight" if args.embedding else "model_preflight"
    try:
        result = asyncio.run(
            (probe_embedding if args.embedding else probe)(args.env_file)
        )
    except Exception as exc:
        result = dict(status="failed", error=error_record(exc, name))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    (args.output_dir / f"{name}.json").write_text(text, encoding="utf-8")
    (args.output_dir / f"{name}.log").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
