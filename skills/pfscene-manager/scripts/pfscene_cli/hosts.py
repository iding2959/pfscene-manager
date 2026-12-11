"""内网主机索引：把「192.168.1.52 是谁」和「argocd 是哪台」这两件事做成一等公民。

为什么要它：端口转发的真正难点不是点表单，而是**不知道目标是谁**。现场 100+ 条规则里
名字全是 java-ssh / web-email / argocd 这种人工缩写，先能按名字查到 IP，`--target` 才敢用名字。

四个来源（都是只读页面，随便查）：
- ARP        /diag_arp.php              在线主机 IP↔MAC↔主机名
- DHCP 租约  /status_dhcp_leases.php    动态租约（?all=1 连静态一起）
- 静态映射   /services_dhcp.php?if=lan  绑定 IP 的固定主机
- DNS 覆盖   /services_unbound.php      主机名 → IP 的 resolver 覆盖
"""

from typing import Dict, List, Optional

from . import PageError
from . import dom
from .session import Session


def _rows_by_header(session: Session, path: str, keywords: List[str]) -> List[dict]:
    """通用取表：找到同时含 keywords 的表头，再按表头名取列（各页面列序不一致，按名字取更稳）。"""
    page = session.get(path)
    root = dom.parse(page)
    out: List[dict] = []
    for table in root.find_all("table"):
        headers = dom.table_headers(table)
        if not headers or not all(any(k in h for h in headers) for k in keywords):
            continue
        for row in dom.table_rows(table):
            record: Dict[str, str] = {}
            for index, header in enumerate(headers):
                record[header] = row.cell(index)
            if record:
                out.append(record)
    return out


def _pick(record: Dict[str, str], *names: str) -> str:
    for name in names:
        if name in record and record[name]:
            return record[name]
    return ""


def arp_entries(session: Session) -> List[dict]:
    rows = _rows_by_header(session, "/diag_arp.php", ["IP地址", "MAC地址"])
    entries = []
    for row in rows:
        entries.append(
            {
                "ip": _pick(row, "IP地址", "IP address"),
                "mac": _pick(row, "MAC地址", "MAC address"),
                "name": _pick(row, "主机名", "Hostname"),
                "iface": _pick(row, "接口", "Interface"),
                "state": _pick(row, "状态", "Status"),
                "source": "arp",
            }
        )
    return [entry for entry in entries if entry["ip"]]


def dhcp_leases(session: Session) -> List[dict]:
    rows = _rows_by_header(session, "/status_dhcp_leases.php?all=1", ["IP地址", "MAC地址", "主机名"])
    entries = []
    for row in rows:
        entries.append(
            {
                "ip": _pick(row, "IP地址", "IP address"),
                "mac": _pick(row, "MAC地址", "MAC address"),
                "name": _pick(row, "主机名", "Hostname"),
                "iface": "",
                "state": _pick(row, "开始", "Start"),
                "descr": _pick(row, "描述", "Description"),
                "source": "dhcp",
            }
        )
    return [entry for entry in entries if entry["ip"]]


def static_mappings(session: Session, iface: str = "lan") -> List[dict]:
    rows = _rows_by_header(session, f"/services_dhcp.php?if={iface}", ["MAC地址", "IP地址", "主机名"])
    entries = []
    for row in rows:
        entries.append(
            {
                "ip": _pick(row, "IP地址", "IP address"),
                "mac": _pick(row, "MAC地址", "MAC address"),
                "name": _pick(row, "主机名", "Hostname"),
                "iface": iface,
                "state": "static",
                "descr": _pick(row, "描述", "Description"),
                "source": "dhcp-static",
            }
        )
    return [entry for entry in entries if entry["ip"]]


def dns_overrides(session: Session) -> List[dict]:
    rows = _rows_by_header(session, "/services_unbound.php", ["主机名", "主机的父域"])
    entries = []
    for row in rows:
        host = _pick(row, "主机名", "Host")
        domain = _pick(row, "主机的父域", "Parent domain of host")
        entries.append(
            {
                "ip": _pick(row, "主机返回的IP", "IP returned for host"),
                "name": f"{host}.{domain}".strip("."),
                "iface": "",
                "state": "dns",
                "descr": _pick(row, "描述", "Description"),
                "source": "dns-override",
            }
        )
    return [entry for entry in entries if entry["ip"]]


def collect(session: Session, include_dns: bool = True) -> List[dict]:
    """合并所有来源，按 IP 去重（先出现的优先级高：ARP > 静态 > 租约 > DNS）。"""
    merged: Dict[str, dict] = {}
    sources = [arp_entries, static_mappings, dhcp_leases]
    if include_dns:
        sources.append(dns_overrides)
    for loader in sources:
        try:
            entries = loader(session)
        except PageError:
            continue  # 某个页面不可用（版本差异/权限）不该让整条命令失败
        for entry in entries:
            if not is_ipv4(entry["ip"]):
                continue  # 空表格的占位行（「没有要显示的租约」）会被当成一台主机
            current = merged.get(entry["ip"])
            if current is None:
                merged[entry["ip"]] = entry
                continue
            if not current.get("name") and entry.get("name"):
                current["name"] = entry["name"]
                current["source"] = f"{current['source']}+{entry['source']}"
    return sorted(merged.values(), key=lambda item: _ip_key(item["ip"]))


def _ip_key(ip: str):
    parts = ip.split(".")
    if len(parts) == 4 and all(part.isdigit() for part in parts):
        return tuple(int(part) for part in parts)
    return (999, 999, 999, 999)


def resolve(session: Session, token: str) -> str:
    """`--target` 可以是 IP，也可以是主机名。名字解析失败时把候选列出来，别让用户猜。"""
    token = (token or "").strip()
    if not token:
        raise PageError("目标为空")
    if is_ipv4(token):
        return token
    entries = collect(session)
    wanted = token.lower()
    hits = [
        entry for entry in entries
        if entry.get("name") and (
            entry["name"].lower() == wanted
            or entry["name"].lower().split(".")[0] == wanted
            or wanted in entry["name"].lower()
        )
    ]
    exact = [h for h in hits if h["name"].lower().split(".")[0] == wanted]
    pool = exact or hits
    if len(pool) == 1:
        return pool[0]["ip"]
    if len(pool) > 1:
        detail = ", ".join(f"{h['name']}={h['ip']}" for h in pool[:10])
        raise PageError(f"目标 {token!r} 匹配到多台主机，请直接写 IP：{detail}")
    known = ", ".join(sorted({e["name"] for e in entries if e.get("name")})[:20])
    raise PageError(f"找不到主机 {token!r}；已知主机：{known or '（ARP/租约里没有带名字的条目）'}")


def is_ipv4(text: str) -> bool:
    parts = text.split(".")
    return len(parts) == 4 and all(part.isdigit() and 0 <= int(part) <= 255 for part in parts)


def lookup_ip(session: Session, ip: str) -> Optional[dict]:
    for entry in collect(session):
        if entry["ip"] == ip:
            return entry
    return None