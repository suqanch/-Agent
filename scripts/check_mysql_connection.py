# -*- coding: utf-8 -*-
"""Verify the company MySQL connection through an automatically managed SSH tunnel."""
import argparse
import os
import subprocess
from contextlib import nullcontext
from pathlib import Path

from dotenv import load_dotenv


# Also support direct execution from scripts/.
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.auto_weekly.database import ssh_tunnel


def main() -> None:
    """Check settings or read server metadata; never query business rows."""
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-config", action="store_true")
    parser.add_argument(
        "--no-ssh", action="store_true",
        help="不启动隧道，直接连接 MYSQL_HOST:MYSQL_PORT（含已有手动隧道）",
    )
    args = parser.parse_args()
    required = (
        "MYSQL_HOST", "MYSQL_PORT", "MYSQL_DATABASE",
        "MYSQL_USER", "MYSQL_PASSWORD",
    )
    if not args.no_ssh:
        required += (
            "SSH_HOST", "SSH_PORT", "SSH_USER", "SSH_KEY_PATH",
            "MYSQL_REMOTE_HOST", "MYSQL_REMOTE_PORT",
        )
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        parser.exit(1, "缺少配置：" + ", ".join(missing) + "\n")
    print(f"连接地址：{os.environ['MYSQL_HOST']}:{os.environ['MYSQL_PORT']}")
    print(f"目标库：{os.environ['MYSQL_DATABASE']}；密码：已配置（隐藏）")
    if args.check_config:
        return
    if os.environ.get("MYSQL_SSL", "false").lower() != "false":
        parser.exit(1, "此检查脚本仅配置了不使用 MySQL SSL 的连接。\n")

    import pymysql

    try:
        with nullcontext() if args.no_ssh else ssh_tunnel():
            connection = pymysql.connect(
                host=os.environ["MYSQL_HOST"],
                port=int(os.environ["MYSQL_PORT"]),
                user=os.environ["MYSQL_USER"],
                password=os.environ["MYSQL_PASSWORD"],
                database=os.environ["MYSQL_DATABASE"],
                charset="utf8mb4",
                connect_timeout=10,
                read_timeout=10,
                write_timeout=10,
                autocommit=False,
            )
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET SESSION TRANSACTION READ ONLY")
                    cursor.execute("SELECT DATABASE(), CURRENT_USER(), VERSION()")
                    database, user, version = cursor.fetchone()
                    print(
                        f"连接成功：数据库={database}，"
                        f"登录身份={user}，MySQL={version}",
                    )
                    cursor.execute(
                        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=%s",
                        (os.environ["MYSQL_DATABASE"],),
                    )
                    print(f"当前账号可见的表/视图数量：{cursor.fetchone()[0]}")
            finally:
                try:
                    connection.rollback()
                finally:
                    connection.close()
    except (pymysql.MySQLError, ValueError) as exc:
        code = (
            exc.args[0]
            if exc.args and isinstance(exc.args[0], int) else "unknown"
        )
        parser.exit(
            1,
            f"MySQL 连接检查失败（错误码 {code}）。"
            "请检查隧道、账号权限及数据库名。\n",
        )
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"连接准备失败：{exc}\n")



if __name__ == "__main__":
    main()
