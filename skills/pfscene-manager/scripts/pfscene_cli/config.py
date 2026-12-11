"""配置来源与优先级：命令行参数 > 环境变量 > 配置文件 > 默认值。

凭据绝不写进代码：本仓库要公开发布，硬编码口令等同泄漏。pfSense 现场普遍是自签证书，
所以默认关闭证书校验（--verify 可打开），并把这条写进 SKILL.md 的坑里。
"""

import argparse
import dataclasses
import json
import os
from typing import Any, Dict, Optional

from . import UsageError

DEFAULT_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".pfscene", "config.json")
DEFAULT_TIMEOUT = 30.0
DEFAULT_USER = "admin"


@dataclasses.dataclass(frozen=True)
class Config:
    url: str
    username: str
    password: str
    timeout: float
    verify: bool
    # auto=有 RESTAPI 就用 API，否则表单；也可强制 api/gui
    backend: str = "auto"


def load_config_file(path: str, explicit: bool) -> Dict[str, Any]:
    """显式指定的配置文件缺失算参数错误；默认路径缺失只是「没配过」。"""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        if explicit:
            raise UsageError(f"配置文件不存在: {path}")
        return {}
    except OSError as exc:
        raise UsageError(f"配置文件无法读取: {path}: {exc}")
    except ValueError as exc:
        raise UsageError(f"配置文件不是合法 JSON: {path}: {exc}")
    if not isinstance(data, dict):
        raise UsageError(f"配置文件顶层必须是 JSON 对象: {path}")
    return data


def normalize_url(value: str) -> str:
    """容忍只写 host:port；末尾斜杠必须去掉，否则拼出 //firewall_nat.php。"""
    url = (value or "").strip()
    if not url:
        return ""
    if not (url.startswith("http://") or url.startswith("https://")):
        url = "https://" + url
    return url.rstrip("/")


def resolve_config(args: argparse.Namespace) -> Config:
    explicit = getattr(args, "config", None)
    path = explicit or DEFAULT_CONFIG_PATH
    file_cfg = load_config_file(path, bool(explicit))

    url = normalize_url(
        getattr(args, "url", None) or os.environ.get("PFSENSE_URL") or file_cfg.get("url", "")
    )
    if not url:
        raise UsageError(
            "缺少 pfSense 地址：用 --url、环境变量 PFSENSE_URL 或配置文件 "
            f"{DEFAULT_CONFIG_PATH} 的 url 字段"
        )

    username = (
        getattr(args, "username", None)
        or os.environ.get("PFSENSE_USER")
        or file_cfg.get("username")
        or DEFAULT_USER
    )
    password = (
        getattr(args, "password", None)
        or os.environ.get("PFSENSE_PASS")
        or file_cfg.get("password")
        or ""
    )
    if not password:
        raise UsageError(
            "缺少密码：用 --password、环境变量 PFSENSE_PASS 或配置文件的 password 字段"
        )

    timeout = float(getattr(args, "timeout", None) or file_cfg.get("timeout") or DEFAULT_TIMEOUT)

    verify = False
    if getattr(args, "verify", False):
        verify = True
    elif isinstance(file_cfg.get("verify"), bool):
        verify = file_cfg["verify"]

    backend = (
        getattr(args, "backend", None)
        or os.environ.get("PFSENSE_BACKEND")
        or file_cfg.get("backend")
        or "auto"
    )

    return Config(
        url=url,
        username=username,
        password=password,
        timeout=timeout,
        verify=verify,
        backend=str(backend).lower(),
    )


def redact(secret: Optional[str]) -> str:
    """日志里只留头尾，长度也不暴露真实口令长度。"""
    if not secret:
        return "<empty>"
    return f"{secret[:1]}***{secret[-1:]}({len(secret)} chars)"