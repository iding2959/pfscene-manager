"""端口转发的 API 后端：把 `/api/v2/firewall/nat/port_forward*` 包装成与 nat.py 同一套函数。

两边函数的签名/返回值必须一致（都吃 client、都吐 Forward），commands 层才能无感切换。
差异点只在这里收口：

| 语义 | GUI 表单 | REST API |
|---|---|---|
| 目标地址 WAN | `dsttype=wanip` | `destination="wan:ip"` |
| 端口范围 | `dstbeginport` + `dstendport` | `destination_port="8000:8010"` |
| 关联规则 | `filter-rule-association` / `associated-rule-id` | `associated_rule_id`（`""`/`new`/`pass`/`nat_…`） |
| 应用变更 | `POST firewall_nat.php (apply)` | `POST /firewall/apply` |
| 分隔符 | 列表里的 `=====x=====` 行 | **API 不暴露**（返回空） |
"""

import time
from typing import Any, Dict, List, Optional

from . import PageError
from .api import ApiClient
from .nat import Forward

PAGE = "/firewall/nat/port_forwards"
ONE = "/firewall/nat/port_forward"
APPLY = "/firewall/apply"

# GUI 的 filter-rule-association → API 的 associated_rule_id
_ASSOC_TO_API = {"none": "", "add-associated": "new", "add-unassociated": "", "pass": "pass"}
_ASSOC_FROM_API = {"": "none", "new": "add-associated", "pass": "pass"}


def _split_ports(value: Optional[str]) -> tuple:
    """API 用冒号表示范围（`8000:8010`），GUI 用两个字段；这里统一成 (begin, end)。"""
    text = (value or "").strip()
    if not text:
        return "", ""
    if ":" in text:
        begin, _, end = text.partition(":")
        return begin.strip(), end.strip()
    return text, ""


def _join_ports(forward: Forward) -> Optional[str]:
    port = str(forward.get("port") or "").strip()
    if not port:
        return None
    end = str(forward.get("port_end") or "").strip()
    return f"{port}:{end}" if end else port


def _dst_to_api(value: Optional[str]) -> str:
    text = (value or "wanip").strip()
    return {"wanip": "wan:ip", "self": "(self)"}.get(text, text)


def _dst_from_api(value: Optional[str]) -> str:
    """归一成与 GUI 后端相同的语义值，声明式 diff 才不会因为写法不同误报。"""
    text = (value or "").strip()
    if text in ("wan:ip", "wan_ip"):
        return "wanip"
    return text


def _to_forward(obj: Dict[str, Any]) -> Forward:
    begin, end = _split_ports(obj.get("destination_port"))
    return Forward(
        id=str(obj.get("id")),
        iface=obj.get("interface", ""),
        ipprotocol=obj.get("ipprotocol", "inet"),
        proto=obj.get("protocol", ""),
        src=obj.get("source", "any"),
        src_port=obj.get("source_port") or "",
        dst=_dst_from_api(obj.get("destination")),
        port=begin,
        port_end=end,
        target=obj.get("target", ""),
        target_port=obj.get("local_port", ""),
        name=obj.get("descr", ""),
        enabled=not bool(obj.get("disabled")),
        associated=bool(obj.get("associated_rule_id")),
        assoc_rule_id=obj.get("associated_rule_id", ""),
        nat_reflection=obj.get("natreflection") or "default",
    )


def _body(forward: Forward, include_assoc: bool = False) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "interface": forward.get("iface") or "wan",
        "ipprotocol": forward.get("ipprotocol") or "inet",
        "protocol": forward.get("proto") or "tcp",
        "source": forward.get("src") or "any",
        "destination": _dst_to_api(forward.get("dst")),
        "destination_port": _join_ports(forward),
        "target": forward.get("target") or "",
        "local_port": str(forward.get("target_port") or forward.get("port") or ""),
        "descr": forward.get("name") or "",
        "disabled": not bool(forward.get("enabled", True)),
    }
    reflection = forward.get("nat_reflection")
    if reflection in ("enable", "disable", "purenat"):
        payload["natreflection"] = reflection
    else:
        payload["natreflection"] = None  # null = 用系统默认值，与 GUI 的 default 等价
    if include_assoc:
        payload["associated_rule_id"] = _ASSOC_TO_API.get(
            str(forward.get("assoc") or "add-associated"), "new"
        )
    return payload


# ---------------------------------------------------------------- 读


def list_rules(client: ApiClient) -> List[Forward]:
    payload = client.get(PAGE)
    return [_to_forward(item) for item in payload.get("data", [])]


def find_rule(rules: List[Forward], rule_id: str) -> Forward:
    for rule in rules:
        if str(rule.get("id")) == str(rule_id):
            return rule
    available = ", ".join(str(rule.get("id")) for rule in rules[:20])
    raise PageError(f"找不到端口转发 id={rule_id}（现有 id: {available} …）")


def get_rule(client: ApiClient, rule_id: str) -> Forward:
    payload = client.get(ONE, {"id": rule_id})
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PageError(f"id={rule_id} 的 API 返回里没有规则对象")
    return _to_forward(data)


# ---------------------------------------------------------------- 写


def create_rule(client: ApiClient, forward: Forward) -> str:
    if not forward.get("target"):
        raise PageError("新增端口转发缺少目标地址")
    payload = client.post(ONE, _body(forward, include_assoc=True))
    data = payload.get("data") or {}
    if "id" not in data:
        raise PageError(f"新增端口转发的响应里没有 id：{payload}")
    return str(data["id"])


def update_rule(
    client: ApiClient, rule_id: str, forward: Forward, assoc: Optional[str] = None
) -> None:
    payload = _body(forward)
    payload["id"] = int(rule_id)
    if assoc is not None:
        payload["associated_rule_id"] = _ASSOC_TO_API.get(assoc, "")
    client.patch(ONE, payload)


def delete_rule(client: ApiClient, rule_id: str) -> None:
    client.delete(ONE, {"id": rule_id})
    remaining = {str(rule.get("id")) for rule in list_rules(client)}
    if str(rule_id) in remaining:
        raise PageError(f"删除端口转发 {rule_id} 未生效（规则仍在列表里）")


def toggle_rule(client: ApiClient, rule_id: str) -> None:
    current = get_rule(client, rule_id)
    client.patch(ONE, {"id": int(rule_id), "disabled": bool(current.get("enabled"))})


def set_enabled(client: ApiClient, rule_id: str, enabled: bool) -> bool:
    current = find_rule(list_rules(client), rule_id)
    if bool(current.get("enabled")) == enabled:
        return False
    client.patch(ONE, {"id": int(rule_id), "disabled": not enabled})
    return True


# ---------------------------------------------------------------- 应用


def has_pending(client: ApiClient) -> bool:
    """API 的 `applied=true` 表示「没有待应用变更」。"""
    payload = client.get(APPLY)
    data = payload.get("data") or {}
    return not bool(data.get("applied", True))


def apply_changes(client: ApiClient, settle_seconds: float = 20.0) -> bool:
    """应用后要轮询：POST /firewall/apply 返回的 `applied` 是**调用前**的快照，
    紧接着再查仍然是 false，实测要 1~3 秒脏标志才消失（filter 重载是异步的）。"""
    if not has_pending(client):
        return False
    client.post(APPLY)
    deadline = time.monotonic() + settle_seconds
    while time.monotonic() < deadline:
        if not has_pending(client):
            return True
        time.sleep(1.0)
    raise PageError(
        f"已调用 /firewall/apply，但 {settle_seconds:.0f}s 内仍显示有未应用变更："
        "请到 WebGUI 确认 filter 是否重载失败（Diagnostics → Filter reload）"
    )


# ---------------------------------------------------------------- 只读附属


def separators(client: ApiClient) -> List[str]:
    """分隔符是 WebGUI 的展示功能，API 不暴露——返回空列表而不是报错。"""
    return []


def wan_address(client: ApiClient) -> Dict[str, str]:
    payload = client.get("/interfaces")
    for item in payload.get("data") or []:
        if item.get("id") == "wan":
            return {
                "ipv4": str(item.get("ipaddr") or ""),
                "gateway": str(item.get("gateway") or ""),
                "mac": str(item.get("mac") or ""),
                "status": str(item.get("status") or ""),
            }
    return {}


def aliases(client: ApiClient) -> List[Dict[str, str]]:
    payload = client.get("/firewall/aliases")
    rows = []
    for item in payload.get("data") or []:
        rows.append(
            {
                "name": item.get("name", ""),
                "type": item.get("type", ""),
                "values": ", ".join(item.get("address") or []),
                "descr": item.get("descr", ""),
            }
        )
    return rows