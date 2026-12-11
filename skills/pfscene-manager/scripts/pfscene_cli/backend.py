"""后端选择：`auto` 先探 RESTAPI，不可用就回落 WebGUI 表单。

探测定量：一次 `GET /api/v2/system/version`（Basic 鉴权）。注意 —— 装了包但账号没有
API 权限时会 401，这种情况也回落 GUI，不要把用户卡死。
"""

import functools
from typing import Any

from . import PageError, UsageError
from . import nat, nat_api
from .api import ApiClient, probe
from .config import Config
from .session import Session

MODES = ("auto", "api", "gui")


class Backend:
    """把 (实现模块, client) 绑成对象：`backend.list_rules()` 等价于 `nat.list_rules(client)`。"""

    def __init__(self, name: str, impl: Any, client: Any) -> None:
        self.name = name
        self.client = client
        self._impl = impl

    def __getattr__(self, item: str):
        target = getattr(self._impl, item)
        return functools.partial(target, self.client)

    def __repr__(self) -> str:
        return f"Backend({self.name})"


def open_backend(cfg: Config, mode: str = "auto") -> Backend:
    mode = (mode or "auto").lower()
    if mode not in MODES:
        raise UsageError(f"--backend 只能是 {MODES}，收到 {mode!r}")

    if mode in ("auto", "api"):
        info = probe(cfg)
        if info is not None:
            return Backend("api", nat_api, ApiClient(cfg))
        if mode == "api":
            raise PageError(
                "REST API 不可用：确认已安装 pfSense-pkg-RESTAPI、且 auth_mode 允许 Basic 鉴权"
                "（本仓库附 references/api.md 的安装步骤）"
            )
    return Backend("gui", nat, Session(cfg))


def gui_session(cfg: Config) -> Session:
    """主机索引/分隔符/raw 这些只有 WebGUI 页面才有，随时按需新建一个会话。"""
    return Session(cfg)