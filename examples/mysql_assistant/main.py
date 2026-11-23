# -*- coding: utf-8 -*-
"""Company-model console; database tools will be added after connection setup."""
import argparse
import asyncio
import json
from pathlib import Path

from config import ENV_PATH, load_config


async def main() -> None:
    """Check local settings, verify a model reply, or open the console."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env-file", type=Path, default=ENV_PATH,
        help="配置文件路径，默认读取项目根目录 .env",
    )
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--check-config", action="store_true")
    checks.add_argument("--check-model", action="store_true")
    args = parser.parse_args()
    try:
        settings = load_config(args.env_file)
    except (ValueError, TypeError, OSError):
        # Conversion errors may contain secret values; do not echo raw errors.
        parser.exit(1, "配置读取失败：检查 .env 密钥、端口、超时及重试次数。\n")
    config = settings["model"]
    if args.check_config:
        print(json.dumps({
            "model": config["name"],
            "base_url": config["base_url"],
            "api_key_configured": bool(config.get("api_key")),
            "database_host": settings["database"]["host"],
            "database_port": settings["database"]["port"],
            "database_name": settings["database"]["database"],
            "database_password_configured": bool(settings["database"]["password"]),
            "database_connected": False,
        }, ensure_ascii=False, indent=2))
        return

    from agentscope.agent import Agent
    from agentscope.console import launch_console
    from agentscope.credential import OpenAICredential
    from agentscope.message import UserMsg
    from agentscope.model import OpenAIChatModel

    model = OpenAIChatModel(
        credential=OpenAICredential(
            api_key=config["api_key"],
            base_url=config["base_url"],
        ),
        model=config["name"],
        stream=True,
        max_retries=config["max_retries"],
        client_kwargs={"timeout": config["timeout"], "max_retries": 0},
    )
    try:
        agent = Agent(
            name="数据库助手",
            system_prompt=(
                "请用中文回答。你是企业数据查询助手。"
                "当前尚未接入数据库或数据库查询工具，"
                "不得声称已查库或编造查询结果。"
                "可以解释 SQL 和协助用户准备数据库连接信息。"
            ),
            model=model,
        )
        if args.check_model:
            reply = await agent.reply(UserMsg(
                name="user",
                content="这是模型连通性测试，请只回复：连接成功",
            ))
            text = reply.get_text_content()
            if not text:
                raise RuntimeError("模型未返回文字内容。")
            print(f"模型已返回：{text}")
        else:
            print(f"模型：{config['name']}；正式启动")
            await launch_console(agent)
    finally:
        await model.client.close()


if __name__ == "__main__":
    asyncio.run(main())
