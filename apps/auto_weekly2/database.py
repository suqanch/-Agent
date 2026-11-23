"""只读数据库连接及两个固定查询工具；不接受模型 SQL。"""

import socket
import subprocess
import time
from contextlib import contextmanager

import pymysql

from .resources import load_sql


@contextmanager
def connect(v, no_ssh=False):
    tunnel = None
    connection = None
    try:
        if str(v.get("MYSQL_SSL", "false")).lower() != "false":
            raise ValueError("当前入口仅支持 MYSQL_SSL=false")
        if not no_ssh:
            host, port = (
                v.get("MYSQL_HOST", "127.0.0.1"),
                int(v.get("MYSQL_PORT", 13306)),
            )
            if host != "127.0.0.1":
                raise ValueError("自动隧道需要 MYSQL_HOST=127.0.0.1，直连请用 --no-ssh")
            with socket.socket() as check:
                check.bind((host, port))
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
                    v["SSH_KEY_PATH"],
                    "-p",
                    str(v.get("SSH_PORT", 22088)),
                    "-L",
                    f"{host}:{port}:{v['MYSQL_REMOTE_HOST']}:{v.get('MYSQL_REMOTE_PORT', 3306)}",
                    f"{v['SSH_USER']}@{v['SSH_HOST']}",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            for _ in range(150):
                if tunnel.poll() is not None:
                    raise RuntimeError("SSH 隧道启动失败")
                try:
                    with socket.create_connection((host, port), timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("SSH 隧道启动超时")
        connection = pymysql.connect(
            host=v.get("MYSQL_HOST", "127.0.0.1"),
            port=int(v.get("MYSQL_PORT", 13306)),
            user=v["MYSQL_USER"],
            password=v["MYSQL_PASSWORD"],
            database=v["MYSQL_DATABASE"],
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=10,
            read_timeout=30,
            autocommit=False,
        )
        with connection.cursor() as c:
            for sql in (
                load_sql("session_isolation"),
                load_sql("session_timeout"),
                load_sql("session_readonly"),
            ):
                c.execute(sql)
        yield connection
    finally:
        if connection:
            try:
                connection.rollback()
            finally:
                connection.close()
        if tunnel:
            tunnel.terminate()
            try:
                tunnel.wait(timeout=5)
            except subprocess.TimeoutExpired:
                tunnel.kill()
                tunnel.wait()


class Database:
    def __init__(self, connection, scope, log):
        self.connection, self.scope, self.log = connection, scope, log
        self.where = load_sql("scope")
        self.params = [scope["tenant_id"], scope["start"], scope["end"]]
        for field in ("account_id", "industry"):
            if scope.get(field) is not None:
                self.where += load_sql("scope_equal", field=field)
                self.params.append(scope[field])

    def query(self, sql, params):
        started = time.monotonic()
        self.log("sql_input", dict(sql=sql, params=params))
        with self.connection.cursor() as c:
            c.execute(sql, params)
            rows = c.fetchall()
        self.log(
            "sql_output", dict(seconds=round(time.monotonic() - started, 3), rows=rows)
        )
        return rows

    def statistics_rows(self):
        calls = self.query(
            load_sql("calls", scope=self.where),
            self.params,
        )
        details = self.query(
            load_sql("detail_counts", scope=self.where),
            self.params,
        )
        tags = self.query(
            load_sql("tag_counts", scope=self.where),
            self.params,
        )
        return calls, details, tags

    def search_calls(
        self,
        keyword=None,
        tag_name=None,
        tag_value=None,
        label_name=None,
        text_result=None,
        detail_type=None,
        duration_min=None,
        duration_max=None,
        cursor="",
        limit=10,
    ):
        where, params = self.where, list(self.params)
        where += load_sql("cursor")
        params.append(cursor)
        if keyword:
            where += load_sql("keyword")
            params.append(
                "%"
                + keyword.replace("=", "==").replace("%", "=%").replace("_", "=_")
                + "%"
            )
        for table, alias, fields in (
            (
                "call_tag_detail",
                "t",
                [("tag_name", tag_name), ("tag_value", tag_value)],
            ),
            (
                "call_record_analyze_result_detail",
                "d",
                [
                    ("label_name", label_name),
                    ("text_result", text_result),
                    ("type", detail_type),
                ],
            ),
        ):
            conditions = [
                (field, value) for field, value in fields if value is not None
            ]
            if conditions:
                where += (
                    load_sql("exists", table=table, alias=alias)
                    + "".join(
                        load_sql("field_equal", alias=alias, field=field)
                        for field, _ in conditions
                    )
                    + ")"
                )
                params.extend(value for _, value in conditions)
        for operator, value in [(">=", duration_min), ("<=", duration_max)]:
            if value is not None:
                where += load_sql("duration", operator=operator)
                params.append(value)
        limit = max(1, min(int(limit), 20))
        rows = self.query(
            load_sql("search_calls", where=where),
            params + [limit + 1],
        )
        return dict(
            calls=rows[:limit],
            next_cursor=rows[limit - 1]["call_id"] if len(rows) > limit else None,
        )

    def get_call(self, call_id, offset=0, limit=100):
        limit, offset = max(1, min(int(limit), 100)), max(0, int(offset))
        calls = self.query(
            load_sql("get_call", scope=self.where),
            self.params + [call_id],
        )
        if not calls:
            return dict(error="本次范围内未找到通话")
        rows = self.query(
            load_sql("asr", scope=self.where),
            self.params + [call_id, limit + 1, offset],
        )
        page = rows[:limit]
        return dict(
            call=calls[0],
            segments=page,
            transcript="\n".join(
                f"[{r['begin']}–{r['end']}] 说话人{r['spk']}：{r['text'] or ''}"
                for r in page
            ),
            next_offset=offset + limit if len(rows) > limit else None,
            message="无转写" if not rows else "",
        )
