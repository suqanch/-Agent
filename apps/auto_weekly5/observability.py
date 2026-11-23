"""app5 的最小run.log配置。"""

import logging
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def session_logging(settings, directory):
    """将应用及AgentScope日志追加到当前会话的run.log。"""
    path = Path(directory) / settings.log_file
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setLevel(settings.log_level)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s",
            "%Y-%m-%d %H:%M:%S",
        ),
    )
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    if previous_level > getattr(logging, settings.log_level):
        root.setLevel(settings.log_level)
    try:
        yield path
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)
        handler.close()
