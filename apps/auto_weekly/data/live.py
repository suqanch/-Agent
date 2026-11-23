"""公司数据库数据源：保持只读事务并按需读取 ASR 正文。"""

from datetime import datetime
from typing import Any

from apps.auto_weekly.agents.query_tools import QueryTools
from apps.auto_weekly.data.snapshot import (
    INPUT_VERSION,
    REQUIRED,
    SNAPSHOT_VERSION,
    scope_sql,
    specs,
)
from apps.auto_weekly.data.sql_loader import load_sql


class CompanySource:
    """管理公司数据库只读事务、固定读取与追加查询状态。"""

    def __init__(self, scope, env_file, no_ssh=False, asr_limit=None, skip_asr=False):
        """初始化实例并保存配置、运行状态及依赖。

        调用：实例创建时调用。
        输入：scope 为租户、时间和可选业务过滤范围；env_file 为模型或数据库配置文件路径；no_ssh 为是否跳过 SSH 隧道；asr_limit 为ASR 核对样本上限；skip_asr 为是否跳过 ASR 核对。
        输出：无；设置实例属性。
        """
        self.budget = None
        self.worker = None
        self.scope, self.env_file, self.no_ssh = scope, env_file, no_ssh
        self.limit, self.skip_asr = asr_limit if asr_limit is not None else 10, skip_asr
        self.asr_mode = "legacy" if asr_limit is not None else "stratified"
        self.count = 0
        self.incomplete = False
        self.disconnected = False
        self.checkpoint = None
        self.mapping = {}
        self.tools = QueryTools(self)
        self.owner: Any = None
        self.connection: Any = None

    def read(self, sql, params):
        """分批读取查询结果并统计数据库访问次数。

        调用：data.database、data.live。
        输入：sql 为待执行或编译的 SQL；params 为SQL 绑定参数。
        输出：结果行列表；连接中断时拒绝继续查询。
        """
        if self.budget is not None:
            self.budget.check()
        if self.disconnected:
            raise RuntimeError("连接已中断")
        self.count += 1
        with self.connection.cursor() as cursor:
            cursor.execute(sql, params)
            rows = []
            while True:
                if self.budget is not None:
                    self.budget.check()
                batch = cursor.fetchmany(1000)
                if not batch:
                    break
                rows.extend(batch)
            return rows

    def load(self):
        """加载固定统计数据和选中 ASR 正文。

        调用：reporting.weekly.run_report（通过 asyncio.to_thread）。
        输入：无。
        输出：清单、数据集、问题列表；开启并持有只读事务。
        """
        from apps.auto_weekly.common.config import load_config
        from apps.auto_weekly.data.database import connect

        if self.budget is not None:
            self.budget.check()
        config = load_config(self.env_file, self.no_ssh)
        self.owner = connect(config, self.no_ssh)
        self.connection = self.owner.__enter__()
        data = {k: [] for k in REQUIRED}
        selected_specs = {
            name: (sql, params, paged)
            for name, _, sql, params, paged in specs(self.scope, True)
        }

        where, params = scope_sql(self.scope)
        for name, filename, is_paged in (
            ("asr_tasks", "report_tasks.sql", False),
            ("asr_segments", "report_segments.sql", True),
        ):
            selected_specs[name] = (
                load_sql("asr/" + filename, scope=where),
                params,
                is_paged,
            )

        def paged(name, ids=None):
            """按递增记录 ID 读取指定数据集。

            调用：data.live。
            输入：name 为查询、数据集或业务特征名称；ids 为通话标识集合。
            输出：结果行列表；可限定所选通话标识。
            """
            sql, prefix, _ = selected_specs[name]
            if ids is not None:
                sql = sql.replace(
                    "AND (%s IS NULL",
                    "AND a.call_id IN ("
                    + ",".join(["%s"] * len(ids))
                    + ") AND (%s IS NULL",
                )
                prefix += tuple(ids)
            result = []
            last = None
            while True:
                page = self.read(sql, prefix + (last, last, 1000))
                if any(r["id"] <= last for r in page) if last is not None else False:
                    raise ValueError("分页未递增")
                result.extend(page)
                if len(page) < 1000:
                    break
                last = page[-1]["id"]
            return result

        for name in ("calls", "tags", "details"):
            data[name] = paged(name)
        if not self.skip_asr:
            sql, params, _ = selected_specs["asr_tasks"]
            data["asr_tasks"] = self.read(sql, params)
            grouped = {}
            for r in data["asr_tasks"]:
                grouped.setdefault(r["call_id"], []).append(r)
            ids = sorted(
                c
                for c, rows in grouped.items()
                if any(
                    r["task_id"] is not None and r["nonempty_segments"] for r in rows
                )
            )[: self.limit]
            data["asr_segments"] = (
                paged("asr_segments", ids) if ids and self.asr_mode == "legacy" else []
            )
        manifest = dict(
            scope=self.scope,
            collected_at=datetime.now().astimezone().isoformat(),
            status="complete",
            snapshot_version=SNAPSHOT_VERSION,
            input_version=INPUT_VERSION,
            asr_collection={"source": "company_database"}
            if not self.skip_asr
            else None,
        )
        return manifest, data, []

    def read_asr(self, call_id, task_id):
        """只读已确认通话及任务；保留原范围约束，按 begin,id 返回完整正文。"""
        where, params = scope_sql(self.scope)
        sql = load_sql("asr/report_segments.sql", scope=where)
        sql = sql.replace(
            "AND (%s IS NULL", "AND a.call_id=%s AND a.task_id=%s AND (%s IS NULL"
        )
        rows, last = [], None
        while True:
            page = self.read(sql, params + (call_id, task_id, last, last, 1000))
            if last is not None and any(r["id"] <= last for r in page):
                raise ValueError("分页未递增")
            rows.extend(page)
            if len(page) < 1000:
                break
            last = page[-1]["id"]
        return rows

    def close(self):
        """关闭当前实例持有的连接资源。

        调用：reporting.weekly.run_report 的清理阶段。
        输入：无。
        输出：无；结束数据库事务并释放连接。
        """
        if self.connection is not None:
            self.owner.__exit__(None, None, None)
            self.connection = None
