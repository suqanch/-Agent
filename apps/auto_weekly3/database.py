"""独立的只读 MySQL 连接；按需使用已有隧道或建立本进程的 SSH 隧道。"""

import socket
import subprocess
import time
from contextlib import contextmanager

import pymysql


@contextmanager
def connection(settings):
    """仅关闭自己建立的隧道；数据库操作在 READ ONLY 事务中执行。"""
    values = settings.values
    host, port = (
        values.get("MYSQL_HOST", "127.0.0.1"),
        int(values.get("MYSQL_PORT", "13306")),
    )
    tunnel, db = None, None
    try:
        if not settings.no_ssh:
            if host != "127.0.0.1":
                raise ValueError("自动隧道需要 MYSQL_HOST=127.0.0.1；直连使用 --no-ssh")
            try:
                with socket.create_connection((host, port), timeout=0.2):
                    pass
            except OSError:
                tunnel = subprocess.Popen(
                    [
                        "ssh",
                        "-N",
                        "-T",
                        "-o",
                        "BatchMode=yes",
                        "-o",
                        "StrictHostKeyChecking=yes",
                        "-o",
                        "ExitOnForwardFailure=yes",
                        "-o",
                        "ConnectTimeout=10",
                        "-i",
                        values["SSH_KEY_PATH"],
                        "-p",
                        str(values.get("SSH_PORT", "22088")),
                        "-L",
                        f"{host}:{port}:{values['MYSQL_REMOTE_HOST']}:{values.get('MYSQL_REMOTE_PORT', '3306')}",
                        f"{values['SSH_USER']}@{values['SSH_HOST']}",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                for _ in range(150):
                    if tunnel.poll() is not None:
                        raise RuntimeError(
                            "SSH 隧道启动失败，请检查主机密钥与 SSH 配置"
                        )
                    try:
                        with socket.create_connection((host, port), timeout=0.1):
                            break
                    except OSError:
                        time.sleep(0.1)
                else:
                    raise TimeoutError("SSH 隧道启动超时")
        ssl = str(values.get("MYSQL_SSL", "false")).lower()
        if ssl not in ("true", "false"):
            raise ValueError("MYSQL_SSL 只能是 true 或 false")
        db = pymysql.connect(
            host=host,
            port=port,
            user=values["MYSQL_USER"],
            password=values["MYSQL_PASSWORD"],
            database=values["MYSQL_DATABASE"],
            charset="utf8mb4",
            autocommit=False,
            cursorclass=pymysql.cursors.SSDictCursor,
            connect_timeout=15,
            read_timeout=600,
            write_timeout=30,
            **({"ssl": {"check_hostname": True}} if ssl == "true" else {}),
        )
        with db.cursor() as cursor:
            cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cursor.execute("START TRANSACTION READ ONLY")
        yield db
    finally:
        if db is not None:
            try:
                db.rollback()
            finally:
                db.close()
        if tunnel is not None:
            tunnel.terminate()
            try:
                tunnel.wait(timeout=5)
            except subprocess.TimeoutExpired:
                tunnel.kill()
                tunnel.wait()
