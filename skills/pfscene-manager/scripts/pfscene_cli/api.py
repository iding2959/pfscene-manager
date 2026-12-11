"""RESTAPI 后端（可选）：pfSense 装了 `pfSense-pkg-RESTAPI` 时用 JSON 接口替代表单抓取。

为什么还要留 GUI：官方 pfSense 没有 API，这个包是第三方的，现场可能没装；而且它有自己的
生命周期——pfSense 升级后必须换对应版本的包。所以两条后端都要能跑，`--backend auto`
优先 API、不可用就回落表单。

鉴权：v2 默认 `Basic`（本地用户库），直接用 WebGUI 的账号口令即可，不额外管 token。
"""

import base64
import json
import ssl
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from . import PageError, UsageError
from .config import Config

API_PREFIX = "/api/v2"
VERSION_PATH = "/system/version"


class ApiClient:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        token = base64.b64encode(f"{cfg.username}:{cfg.password}".encode("utf-8")).decode("ascii")
        self._auth = f"Basic {token}"
        handler = (
            urllib.request.HTTPSHandler()
            if cfg.verify
            else urllib.request.HTTPSHandler(context=ssl._create_unverified_context())
        )
        self._opener = urllib.request.build_opener(handler)

    # ------------------------------------------------------------ 底层

    def request(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        url = self._url(path)
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(url, data=body, method=method.upper())
        request.add_header("Authorization", self._auth)
        request.add_header("Accept", "application/json")
        if body is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with self._opener.open(request, timeout=timeout or self.cfg.timeout) as response:
                raw = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raise _error_from(exc, method, path) from exc
        except urllib.error.URLError as exc:
            raise PageError(f"{method} {path} 不可达: {exc.reason}") from exc
        except TimeoutError as exc:
            raise PageError(f"{method} {path} 超时") from exc
        try:
            data = json.loads(raw) if raw else {}
        except ValueError as exc:
            raise PageError(f"{method} {path} 返回的不是 JSON: {raw[:200]}") from exc
        return data

    def get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if params:
            query = "&".join(f"{key}={value}" for key, value in params.items())
            path = f"{path}?{query}"
        return self.request("GET", path)

    def post(self, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self.request("POST", path, payload or {})

    def patch(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.request("PATCH", path, payload)

    def delete(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if params:
            query = "&".join(f"{key}={value}" for key, value in params.items())
            path = f"{path}?{query}"
        return self.request("DELETE", path)

    # ------------------------------------------------------------ 探测

    def version(self) -> Dict[str, Any]:
        return self.request("GET", VERSION_PATH).get("data", {})

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        if not path.startswith(API_PREFIX):
            path = API_PREFIX + path
        return self.cfg.url + path


def _error_from(exc: urllib.error.HTTPError, method: str, path: str) -> Exception:
    raw = exc.read().decode("utf-8", "replace")
    detail = raw
    try:
        parsed = json.loads(raw)
        detail = f"{parsed.get('response_id', '')} {parsed.get('message', '')} {parsed.get('data', '')}".strip()
    except ValueError:
        pass
    if exc.code == 401:
        return PageError(
            f"{method} {path} -> 401 鉴权失败：API 的 auth_mode 可能不是 Basic，"
            f"或账号口令不对（{detail[:200]}）"
        )
    if exc.code == 404:
        return PageError(f"{method} {path} -> 404：该 API 版本没有这个端点（{detail[:200]}）")
    return PageError(f"{method} {path} -> HTTP {exc.code}: {detail[:300]}")


def probe(cfg: Config) -> Optional[Dict[str, Any]]:
    """探测 API 是否可用且鉴权通过。不可用时返回 None（由调用方回落 GUI）。"""
    try:
        return ApiClient(cfg).version()
    except (PageError, UsageError):
        return None