"""SSH 隧道与 MySQL 只读事务的创建及清理。"""

import os
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

import pymysql

from apps.auto_weekly.data.sql_loader import load_sql


@contextmanager
def ssh_tunnel(values=None):
    """按配置建立并清理 SSH 转发隧道。

    调用：data.database。
    输入：values 为连接配置或取值函数。
    输出：上下文管理器：建立转发后产出 None；退出时释放隧道。
    约束：Own one foreground SSH process and always clean it up.
    """
    values = os.environ if values is None else values
    host = values["MYSQL_HOST"]
    port = int(values["MYSQL_PORT"])
    if host != "127.0.0.1":
        raise ValueError("自动隧道要求 MYSQL_HOST=127.0.0.1。直连请使用 --no-ssh。")
    key = Path(values["SSH_KEY_PATH"]).expanduser()
    if not key.is_file():
        raise ValueError("SSH 私钥文件不存在。")
    # Refuse an occupied port rather than silently using an unrelated service.
    with socket.socket() as probe:
        try:
            probe.bind((host, port))
        except OSError:
            raise RuntimeError(
                "本机隧道端口已占用。已有隧道时可使用 --no-ssh，或修改 MYSQL_PORT。",
            ) from None
    forward = (
        f"{host}:{port}:{values['MYSQL_REMOTE_HOST']}:"
        f"{int(values['MYSQL_REMOTE_PORT'])}"
    )
    with tempfile.TemporaryDirectory(prefix="as-ssh-") as directory:
        control = str(Path(directory) / "ctl")
        target = f"{values['SSH_USER']}@{values['SSH_HOST']}"
        command = [
            "ssh",
            "-N",
            "-T",
            "-M",
            "-S",
            control,
            "-o",
            "ControlPersist=no",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            "ConnectTimeout=10",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=2",
            "-i",
            str(key),
            "-p",
            str(int(values["SSH_PORT"])),
            "-L",
            forward,
            target,
        ]
        with tempfile.TemporaryFile(mode="w+") as errors:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errors,
            )
            try:
                deadline = time.monotonic() + 15
                while True:
                    if process.poll() is not None:
                        errors.seek(0)
                        detail = errors.read().strip()[-2000:]
                        raise RuntimeError(f"SSH 隧道启动失败：{detail}")
                    if Path(control).exists():
                        status = subprocess.run(
                            ["ssh", "-S", control, "-O", "check", target],
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            timeout=2,
                            check=False,
                        )
                        if status.returncode == 0:
                            break
                    if time.monotonic() >= deadline:
                        raise RuntimeError("SSH 隧道启动超时。")
                    time.sleep(0.1)
                print("SSH 隧道已建立；检查结束后将自动关闭。")
                yield
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


@contextmanager
def connect(values, no_ssh=False):
    """建立只读一致性数据库事务并负责连接清理。

    调用：data.database、data.live、reporting.cli。
    输入：values 为连接配置或取值函数；no_ssh 为是否跳过 SSH 隧道。
    输出：上下文管理器：提供 MySQL 连接；退出时结束事务与隧道。
    """
    with nullcontext() if no_ssh else ssh_tunnel(values):
        connection = pymysql.connect(
            host=values["MYSQL_HOST"],
            port=int(values["MYSQL_PORT"]),
            user=values["MYSQL_USER"],
            password=values["MYSQL_PASSWORD"],
            database=values["MYSQL_DATABASE"],
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=10,
            read_timeout=20,
            write_timeout=10,
            autocommit=False,
        )
        try:
            with connection.cursor() as cursor:
                for template in (
                    "session/isolation.sql",
                    "session/read_only.sql",
                    "session/query_timeout.sql",
                    "session/snapshot.sql",
                ):
                    cursor.execute(load_sql(template))
            yield connection
        finally:
            try:
                connection.rollback()
            finally:
                connection.close()
