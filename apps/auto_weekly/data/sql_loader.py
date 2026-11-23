"""加载静态 SQL 模板，业务值仍通过数据库参数绑定。"""

from apps.auto_weekly.common.paths import RESOURCE_ROOT

SQL_DIRECTORY = RESOURCE_ROOT / "sql"


def load_sql(name, **fragments):
    """读取指定 SQL 模板并填充程序控制的片段。

    调用：data.baseline、data.database、data.discovery、data.snapshot。
    输入：name 为查询、数据集或业务特征名称；fragments 为程序控制的 SQL 模板片段。
    输出：保留业务值绑定占位符的 SQL 字符串。
    约束：Only pass program-controlled SQL fragments, never user-provided values.  Tenant IDs, dates and tag values remain %s placeholders for PyMySQL. Relative paths allow the filters/ fragment directory, not arbitrary files.
    """
    path = (SQL_DIRECTORY / name).resolve()
    if not path.is_relative_to(SQL_DIRECTORY.resolve()) or path.suffix != ".sql":
        raise ValueError("SQL 模板必须位于 auto_weekly/resources/sql 中")
    return path.read_text(encoding="utf-8").strip().format(**fragments)
