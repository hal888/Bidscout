"""
数据源抽象基类定义模块。

所有外部接单数据源（Freelancer API、邮箱 IMAP、公开 RSS 等）均须继承 BaseSource，
保证主调度器与核心管道可以用统一方式调用任意数据源。
"""

from abc import ABC, abstractmethod

from src.models import JobItem


class BaseSource(ABC):
    """接单数据源统一抽象基类。"""

    @property
    @abstractmethod
    def name(self) -> str:
        """返回数据源名称，用于日志与监控标识。"""

    @abstractmethod
    def fetch_jobs(self) -> list[JobItem]:
        """
        拉取当前最新一批项目列表。

        返回：
            标准化后的 JobItem 对象列表（按约定，单个请求失败应内部记录日志并返回空列表，不中断主进程）
        """
