"""声明式端口转发：把「一堆规则」当配置管，而不是一条条点表单。

清单形态（JSON，也可写成 YAML 后用 jq 转换；本工具只吃 JSON，避免引入第三方解析器）：

    {
      "version": 1,
      "interface": "wan",
      "prune_descr_prefix": "psm:",
      "forwards": [
        {"name": "psm:argocd", "port": 20001, "target": "192.168.1.153", "target_port": 30880},
        {"name": "psm:mysql",  "port": 3306,  "target": "192.168.1.60",  "proto": "tcp"}
      ]
    }

匹配键用描述（descr）而不是端口：端口会漂移，名字是人类给的语义标识。删规则必须显式
声明 `prune_descr_prefix`——现场 100+ 条规则里混着大量手工规则，任何「默认全量对齐」
的语义都会误删业务。
"""

import json
from typing import Any, Dict, List, Optional, Tuple

from . import PageError, UsageError
from .nat import Forward

SPEC_VERSION = 1
MANAGED_KEYS = ("iface", "proto", "src", "dst", "port", "port_end", "target", "target_port", "enabled")


def load(path: str) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        raise UsageError(f"清单文件不存在: {path}")
    except ValueError as exc:
        raise UsageError(f"清单不是合法 JSON: {path}: {exc}")
    if not isinstance(data, dict):
        raise UsageError("清单顶层必须是对象（含 forwards 数组）")
    if not isinstance(data.get("forwards"), list):
        raise UsageError("清单缺少 forwards 数组")
    version = data.get("version", SPEC_VERSION)
    if version != SPEC_VERSION:
        raise UsageError(f"清单 version={version} 不受支持（当前 {SPEC_VERSION}）")
    return data


def normalize(spec: Dict[str, Any]) -> List[Forward]:
    """清单条目 → 规范化 Forward。缺省值集中在这里，避免每条命令自己补一遍。"""
    default_iface = spec.get("interface") or "wan"
    defaults = spec.get("defaults") or {}
    forwards: List[Forward] = []
    seen: Dict[str, int] = {}
    for index, raw in enumerate(spec["forwards"]):
        if not isinstance(raw, dict):
            raise UsageError(f"forwards[{index}] 必须是对象")
        name = str(raw.get("name") or "").strip()
        if not name:
            raise UsageError(f"forwards[{index}] 缺少 name（匹配键，必填）")
        if name in seen:
            raise UsageError(f"清单里 name 重复：{name!r}（第 {seen[name]} 与 {index} 条）")
        seen[name] = index

        port = str(raw.get("port") or "").strip()
        if not port:
            raise UsageError(f"{name}: 缺少 port")
        if "-" in port:
            begin, _, end = port.partition("-")
            port, port_end = begin.strip(), end.strip()
        else:
            port_end = str(raw.get("port_end") or "").strip()

        forward = Forward(
            name=name,
            iface=str(raw.get("interface") or defaults.get("interface") or default_iface),
            proto=str(raw.get("proto") or defaults.get("proto") or "tcp"),
            src=str(raw.get("src") or defaults.get("src") or "any"),
            dst=str(raw.get("dst") or defaults.get("dst") or "wanip"),
            port=port,
            port_end=port_end,
            target=str(raw.get("target") or ""),
            target_port=str(raw.get("target_port") or port),
            enabled=bool(raw.get("enabled", True)),
            assoc=str(raw.get("assoc") or defaults.get("assoc") or "add-associated"),
            nat_reflection=str(raw.get("nat_reflection") or "default"),
        )
        if not forward["target"]:
            raise UsageError(f"{name}: 缺少 target（目标内网 IP 或主机名）")
        forwards.append(forward)
    return forwards


def diff(spec: Dict[str, Any], current: List[Forward]) -> Dict[str, List[Any]]:
    """返回 {add, update, orphan}。update 带字段级差异，便于 dry-run 直接给人看。"""
    wanted = normalize(spec)
    by_name = {rule.name: rule for rule in current if rule.name}
    plan: Dict[str, List[Any]] = {"add": [], "update": [], "orphan": []}

    for forward in wanted:
        existing = by_name.get(forward.name)
        if existing is None:
            plan["add"].append(forward)
            continue
        changes = compare(existing, forward)
        if changes:
            plan["update"].append({"rule": existing, "want": forward, "changes": changes})

    prefix = spec.get("prune_descr_prefix")
    if prefix:
        wanted_names = {forward.name for forward in wanted}
        plan["orphan"] = [
            rule for rule in current
            if rule.name.startswith(prefix) and rule.name not in wanted_names
        ]
    return plan


def compare(existing: Forward, wanted: Forward) -> List[Tuple[str, str, str]]:
    """只比对本工具管理的字段；返回 (字段, 现值, 期望值)。"""
    changes: List[Tuple[str, str, str]] = []

    def note(field: str, current: Any, want: Any) -> None:
        if str(current or "") != str(want or ""):
            changes.append((field, str(current or ""), str(want or "")))

    note("interface", (existing.get("iface") or "").lower(), str(wanted.get("iface") or "").lower())
    note("proto", (existing.get("proto") or "").lower(), wanted.get("proto"))
    note("dst", _norm_dst(existing.get("dst")), wanted.get("dst"))
    note("port", existing.get("port"), wanted.get("port"))
    note("target", existing.get("target"), wanted.get("target"))
    note("target_port", existing.get("target_port"), wanted.get("target_port"))
    if bool(existing.get("enabled", True)) != bool(wanted.get("enabled", True)):
        changes.append(("enabled", str(existing.get("enabled")), str(wanted.get("enabled"))))
    return changes


def _norm_dst(value: Optional[str]) -> str:
    """列表页把 wanip 显示成 "WAN address"，期望值写的是 "wanip"，这里归一。"""
    text = (value or "").strip()
    if text.startswith("WAN address"):
        return "wanip"
    if text in ("*", "any", "Any"):
        return "any"
    return text


def export(current: List[Forward], iface: str = "wan") -> Dict[str, Any]:
    """导出当前规则为清单：给既有现场补一份可版本化的起点。"""
    forwards = []
    for rule in current:
        if not rule.name:
            continue  # 没描述的规则无法做匹配键，导出时跳过（会在 CLI 里提示数量）
        forwards.append(
            {
                "name": rule.name,
                "port": rule.get("port"),
                "target": rule.get("target"),
                "target_port": rule.get("target_port"),
                "proto": (rule.get("proto") or "").lower().replace("tcp/udp", "tcp/udp"),
                "dst": _norm_dst(rule.get("dst")),
                "enabled": bool(rule.get("enabled", True)),
            }
        )
    return {"version": SPEC_VERSION, "interface": iface, "forwards": forwards}


def unnamed_count(current: List[Forward]) -> int:
    return sum(1 for rule in current if not rule.name)


def dump(spec: Dict[str, Any]) -> str:
    return json.dumps(spec, indent=2, ensure_ascii=False)


def describe_plan(plan: Dict[str, List[Any]]) -> List[str]:
    lines: List[str] = []
    for forward in plan["add"]:
        lines.append(
            f"+ {forward.name}  {forward.get('iface')}/{forward.get('proto')} "
            f"{forward.get('port')} -> {forward.get('target')}:{forward.get('target_port')}"
        )
    for item in plan["update"]:
        detail = ", ".join(f"{field}: {old!r} -> {new!r}" for field, old, new in item["changes"])
        lines.append(f"~ {item['want'].name} (id={item['rule'].get('id')})  {detail}")
    for rule in plan["orphan"]:
        lines.append(f"- {rule.name} (id={rule.get('id')})  端口 {rule.get('port')} 不在清单里")
    return lines


def assert_safe(plan: Dict[str, List[Any]], allow_delete: bool) -> None:
    """孤儿规则只有在显式 --prune 且清单声明了前缀时才允许删。"""
    if plan["orphan"] and not allow_delete:
        names = ", ".join(rule.name for rule in plan["orphan"][:5])
        raise PageError(
            f"清单外还有 {len(plan['orphan'])} 条受管规则（{names}…）：确认要删就加 --prune"
        )