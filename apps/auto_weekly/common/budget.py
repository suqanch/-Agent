"""报告预算和数据库独占线程；取消不与连接清理并发。"""

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor


class TaskBudget:
    """用单调时钟管理业务执行期限。"""

    def __init__(self, seconds):
        """初始化。调用：报告入口；输入：正秒数；输出：预算实例。"""
        if seconds <= 0:
            raise ValueError("task_timeout 必须为正数")
        self.deadline = time.monotonic() + seconds
        self.stopped = threading.Event()

    def check(self):
        """检查取消或超时。调用：数据库循环；输入：无；输出：无，预算耗尽抛出 TimeoutError。"""
        if self.stopped.is_set() or time.monotonic() >= self.deadline:
            raise TimeoutError("任务预算已耗尽")


class DatabaseWorker:
    """所有连接操作在同一线程串行执行。"""

    def __init__(self):
        """初始化。调用：报告入口；输入：无；输出：独占执行器。"""
        self.executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="auto-weekly-db"
        )

    async def call(self, function):
        """提交操作。调用：数据读取及查询工具；输入：无参函数；输出：函数结果。"""
        future = asyncio.get_running_loop().run_in_executor(self.executor, function)
        return await asyncio.shield(future)

    async def close(self, source):
        """清理连接。调用：报告清理；输入：数据源；输出：无，最多等待 60 秒。"""
        try:
            await asyncio.wait_for(self.call(source.close), 60)
        finally:
            self.executor.shutdown(wait=False, cancel_futures=False)
