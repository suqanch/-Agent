"""Read-only MySQL access used by app5 host-side preparation."""

import socket
import subprocess
import time
from contextlib import contextmanager

import pymysql

from .config import positive


@contextmanager
def connection(settings):
    """Open a read-only transaction, creating an SSH tunnel when needed."""
    values = settings.values
    host = values["MYSQL_HOST"]
    port = int(values["MYSQL_PORT"])
    tunnel = None
    db = None
    try:
        if not settings.no_ssh:
            if host != "127.0.0.1":
                raise ValueError("自动隧道需要 MYSQL_HOST=127.0.0.1")
            try:
                with socket.create_connection(
                    (host, port),
                    timeout=positive(values, "SOCKET_PROBE_TIMEOUT"),
                ):
                    pass
            except OSError:
                command = [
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
                    f"ConnectTimeout={positive(values, 'SSH_CONNECT_TIMEOUT', int)}",
                ]
                if values.get("SSH_KEY_PATH"):
                    command += ["-i", values["SSH_KEY_PATH"]]
                command += [
                    "-p",
                    str(values["SSH_PORT"]),
                    "-L",
                    f"{host}:{port}:{values['MYSQL_REMOTE_HOST']}:{values['MYSQL_REMOTE_PORT']}",
                    f"{values['SSH_USER']}@{values['SSH_HOST']}",
                ]
                tunnel = subprocess.Popen(
                    command,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                deadline = time.monotonic() + positive(
                    values,
                    "TUNNEL_START_TIMEOUT",
                )
                while time.monotonic() < deadline:
                    if tunnel.poll() is not None:
                        raise RuntimeError("数据库SSH隧道启动失败")
                    try:
                        with socket.create_connection(
                            (host, port),
                            timeout=positive(values, "SOCKET_PROBE_TIMEOUT"),
                        ):
                            break
                    except OSError:
                        time.sleep(positive(values, "TUNNEL_POLL_SECONDS"))
                else:
                    raise TimeoutError("数据库SSH隧道启动超时")

        ssl_value = str(values["MYSQL_SSL"]).lower()
        if ssl_value not in ("true", "false"):
            raise ValueError("MYSQL_SSL 只能是 true 或 false")
        db = pymysql.connect(
            host=host,
            port=port,
            user=values["MYSQL_USER"],
            password=values["MYSQL_PASSWORD"],
            database=values["MYSQL_DATABASE"],
            charset=values["AUTO_WEEKLY5_MYSQL_CHARSET"],
            autocommit=False,
            cursorclass=pymysql.cursors.SSDictCursor,
            connect_timeout=positive(values, "MYSQL_CONNECT_TIMEOUT", int),
            read_timeout=positive(values, "MYSQL_READ_TIMEOUT", int),
            write_timeout=positive(values, "MYSQL_WRITE_TIMEOUT", int),
            **({"ssl": {"check_hostname": True}} if ssl_value == "true" else {}),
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
                tunnel.wait(timeout=positive(values, "TUNNEL_STOP_TIMEOUT"))
            except subprocess.TimeoutExpired:
                tunnel.kill()
                tunnel.wait()
