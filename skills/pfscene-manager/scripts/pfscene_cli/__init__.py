"""pfscene_cli：pfSense 运维 CLI 的内部实现包。

拆包的理由与 gpustack-manager 一致：SKILL.md 是 Agent 每次必读的入口，实现按职责分文件，
单文件 ≤ 500 行，Agent 只需要读它真正要改的那一个。
"""

VERSION = "0.1.0"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2


class PfError(Exception):
    """所有可预期的失败基类：main() 统一转成退出码，不打印 traceback。"""


class UsageError(PfError):
    """参数/配置用法错误 → 退出码 2。"""


class PageError(PfError):
    """登录失败、页面结构不符、HTTP 错误 → 退出码 1。"""


__all__ = [
    "VERSION",
    "EXIT_OK",
    "EXIT_ERROR",
    "EXIT_USAGE",
    "PfError",
    "UsageError",
    "PageError",
]