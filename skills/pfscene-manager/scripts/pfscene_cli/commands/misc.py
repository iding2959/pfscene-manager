"""只读工具：health / wan / hosts / aliases / sep / api / raw。"""

import json
import re
from typing import Any, Dict

from .. import EXIT_OK, UsageError
from .. import hosts as host_index
from .. import nat, output
from ..api import ApiClient
from ..backend import gui_session, open_backend
from ..config import Config


def _version(cfg: Config, backend: Any) -> str:
    """版本号：API 直接吐 JSON；GUI 从仪表大厅页脚抠。拿不到不算错误。"""
    if backend.name == "api":
        try:
            return str(backend.client.version().get("version", "unknown"))
        except Exception:  # noqa: BLE001 —— 版本号拿不到不该让 health 失败
            return "unknown"
    page = backend.client.get("/index.php")
    match = re.search(r"(\d+\.\d+\.\d+-[A-Za-z0-9.]+)", page)
    return match.group(1) if match else "unknown"


def cmd_health(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    version = _version(cfg, backend)
    rules = backend.list_rules()
    pending = backend.has_pending()
    wan = backend.wan_address()
    payload: Dict[str, Any] = {
        "url": cfg.url,
        "backend": backend.name,
        "version": version,
        "rules": len(rules),
        "enabled": sum(1 for rule in rules if rule.get("enabled")),
        "pending_changes": pending,
        "wan": wan.get("ipv4", ""),
    }
    if args.json:
        output.dump_json(payload)
        return EXIT_OK
    rows = [
        ["地址", cfg.url],
        ["后端", "REST API (/api/v2)" if backend.name == "api" else "WebGUI 表单"],
        ["版本", version],
        ["账号", cfg.username],
        ["端口转发", f"{payload['rules']} 条（启用 {payload['enabled']}）"],
        ["待应用", "有，需要 pf apply" if pending else "无"],
        ["WAN IPv4", payload["wan"] or "-"],
    ]
    print(output.table(["项", "值"], rows))
    return EXIT_OK


def cmd_wan(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    info = backend.wan_address()
    if args.json:
        output.dump_json(info)
        return EXIT_OK
    if not info:
        print("没解析到 WAN 信息：接口页结构可能变了")
        return EXIT_OK
    print(output.table(["项", "值"], [[key, value] for key, value in info.items()]))
    return EXIT_OK


def cmd_hosts(cfg: Config, args: Any) -> int:
    """主机索引只有 WebGUI 页面提供（ARP/租约/静态映射/DNS 覆盖），固定走 GUI。"""
    entries = host_index.collect(gui_session(cfg))
    if args.search:
        needle = args.search.lower()
        entries = [
            entry for entry in entries
            if needle in " ".join(
                str(entry.get(key, "")) for key in ("name", "ip", "mac", "descr")
            ).lower()
        ]
    if args.json:
        output.dump_json(entries)
        return EXIT_OK
    if not entries:
        print("没有主机条目（ARP 表为空？）")
        return EXIT_OK
    rows = [
        [entry.get("name") or "-", entry.get("ip"), entry.get("mac"), entry.get("source"), entry.get("state")]
        for entry in entries
    ]
    print(output.table(["主机名", "IP", "MAC", "来源", "状态"], rows))
    print(f"\n共 {len(entries)} 台")
    return EXIT_OK


def cmd_aliases(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    rows = backend.aliases()
    if args.json:
        output.dump_json(rows)
        return EXIT_OK
    if not rows:
        print("没有防火墙别名")
        return EXIT_OK
    print(output.table(
        ["名称", "类型", "取值", "描述"],
        [[row["name"], row["type"], row["values"], row.get("descr", "")] for row in rows],
    ))
    return EXIT_OK


def cmd_sep(cfg: Config, args: Any) -> int:
    """分隔符是列表页的展示功能，API 不暴露 → 固定读 GUI 页面。"""
    names = nat.separators(gui_session(cfg))
    if args.json:
        output.dump_json(names)
        return EXIT_OK
    if not names:
        print("列表里没有分隔符")
        return EXIT_OK
    for name in names:
        print(f"- {name}")
    print(f"\n共 {len(names)} 个分隔符（只读：本工具不改分隔符与排序）")
    return EXIT_OK


def cmd_api(cfg: Config, args: Any) -> int:
    """REST API 逃生口：API 有 200+ 端点，不需要每个都封装。"""
    method = args.method.upper()
    if method not in ("GET", "POST", "PATCH", "PUT", "DELETE"):
        raise UsageError(f"不支持的方法 {args.method}")
    payload = None
    if args.data:
        try:
            payload = json.loads(args.data)
        except ValueError as exc:
            raise UsageError(f"--data 不是合法 JSON: {exc}")

    client = ApiClient(cfg)
    if method in ("POST", "PATCH", "PUT"):
        data = client.request(method, args.path, payload or {})
    else:
        data = client.request(method, args.path, payload if method == "DELETE" else None)
    output.dump_json(data)
    return EXIT_OK


def cmd_raw(cfg: Config, args: Any) -> int:
    if not args.get and not args.post:
        raise UsageError("raw 需要 --get PATH 或 --post PATH --data k=v")
    session = gui_session(cfg)
    if args.get:
        html = session.get(args.get)
    else:
        fields: Dict[str, str] = {}
        for item in args.data:
            key, _, value = item.partition("=")
            if not key:
                raise UsageError(f"--data 格式应为 k=v，收到 {item!r}")
            fields[key] = value
        _, html = session.post_form(args.post, fields)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(html)
        print(f"已写入 {args.out}（{len(html)} 字节）")
    else:
        print(html)
    return EXIT_OK