"""Batch-export manifest SQL to raw JSONL without model mediation."""

import argparse
import os
import sys
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from runtime.sql_collection import CollectionError, collect_sql  # noqa: E402


def _required(name):
    value = os.environ.get(name, getattr(config, name, None))
    if value is None or not str(value).strip():
        raise CollectionError(f"缺少环境变量 {name}")
    return str(value)


def _positive(name, default=None, cast=float):
    raw = os.environ.get(name, getattr(config, name, None))
    if raw is None:
        if default is None:
            raise CollectionError(f"缺少环境变量 {name}")
        raw = str(default)
    try:
        value = cast(raw)
    except (TypeError, ValueError) as exc:
        raise CollectionError(f"环境变量 {name} 无效") from exc
    if value <= 0:
        raise CollectionError(f"环境变量 {name} 必须为正数")
    return value


def _connection_options():
    ssl_value = _required("MYSQL_SSL").strip().lower()
    if ssl_value not in ("true", "false"):
        raise CollectionError("MYSQL_SSL只能是true或false")
    charset = os.environ.get(
        "ONLINE_SQL_CHARSET", getattr(config, "ONLINE_SQL_CHARSET", "utf8mb4")
    ).strip()
    if not charset:
        raise CollectionError("ONLINE_SQL_CHARSET不能为空")
    return {
        "host": _required("MYSQL_HOST"),
        "port": _positive("MYSQL_PORT", cast=int),
        "user": _required("MYSQL_USER"),
        "password": _required("MYSQL_PASSWORD"),
        "database": _required("MYSQL_DATABASE"),
        "charset": charset,
        "connect_timeout": _positive("ONLINE_SQL_CONNECT_TIMEOUT", 15, int),
        "read_timeout": _positive("ONLINE_SQL_READ_TIMEOUT", 600, int),
        "write_timeout": _positive("ONLINE_SQL_WRITE_TIMEOUT", 30, int),
        "ssl": {"check_hostname": True} if ssl_value == "true" else None,
    }


def _import_pymysql():
    try:
        import pymysql
    except ImportError as exc:
        raise CollectionError(
            "缺少PyMySQL，请先执行: python -m pip install -r requirements.txt"
        ) from exc
    return pymysql


def connection_factory():
    pymysql = _import_pymysql()
    options = _connection_options()

    @contextmanager
    def connect():
        db = pymysql.connect(
            **options,
            autocommit=False,
            cursorclass=pymysql.cursors.SSDictCursor,
        )
        try:
            yield db
        finally:
            try:
                db.rollback()
            finally:
                db.close()

    return connect


def _sanitize_error(exc):
    message = str(exc)
    for name in ("MYSQL_PASSWORD", "MYSQL_USER"):
        value = os.environ.get(name, getattr(config, name, None))
        if value:
            message = message.replace(value, "[REDACTED]")
    return message[:1000]


def collect_from_environment(run_dir, *, only=None, resume=True):
    return collect_sql(
        run_dir,
        connection_factory(),
        only=only,
        resume=resume,
        sanitize_error=_sanitize_error,
        progress=lambda message: print(message, flush=True),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--only", help="只执行manifest中的一个query key")
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="不复用带成功收据的现有结果",
    )
    args = parser.parse_args()
    collect_from_environment(
        args.run_dir,
        only=args.only,
        resume=not args.no_resume,
    )
    print(args.run_dir.resolve())


if __name__ == "__main__":
    main()
