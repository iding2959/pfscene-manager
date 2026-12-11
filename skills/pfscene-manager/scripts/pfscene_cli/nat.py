"""端口转发（Firewall → NAT → Port Forward）的读写实现。

协议是先实测出来的（pfSense 2.7.2-RELEASE，2026-12-10 真机验证），要点：

- 建/改：`POST /firewall_nat_edit.php`，**必须带 `save=Save`**——不带的话 PHP 直接跳过
  保存分支，页面照常渲染，看起来「没报错」，实际什么都没写（这条坑最坑，已记进 pitfalls）
- 删/启停：`?act=del|toggle&id=N` 在前端是 `usepost`，必须 POST + CSRF，GET 无效
- 应用：列表页出现 `NAT配置已更改` 横幅，横幅里是一个 POST 到同页的表单，字段名 `apply`
- 关联防火墙规则：新建时 `filter-rule-association` 决定是否自动生成放行规则；
  编辑已有规则时该字段变成 `associated-rule-id`，要把原值带回去，否则会新建/丢失关联
"""

import re
from typing import Any, Dict, List, Optional

from . import PageError
from . import dom
from .session import Session

NAT_PAGE = "/firewall_nat.php"
EDIT_PAGE = "/firewall_nat_edit.php"

PENDING_MARKERS = ("NAT配置已更改", "NAT configuration has been changed", "The NAT configuration has been changed")

# 新建时 filter-rule-association 的四个取值（None / 加关联规则 / 加无关联规则 / pass）
ASSOC_CHOICES = ("none", "add-associated", "add-unassociated", "pass")

PROTO_CHOICES = ("any", "tcp", "udp", "tcp/udp")


class Forward(dict):
    """一条端口转发的规范化描述（JSON 可直出，供 --json / 声明式清单使用）。

    同时保留 `form` 键指向原始页面字段，方便 set/dup 时原样回写不懂的字段。
    """

    @property
    def name(self) -> str:
        return self.get("name", "")

    def key(self) -> str:
        return self.name or f"{self.get('iface')}:{self.get('proto')}:{self.get('port')}"


def _rule_from_row(row: dom.Row) -> Optional[Forward]:
    """列表页一行 → 规则。列序：勾选/启停/关联/接口/协议/源地址/源端口/目标地址/目标端口/NAT IP/NAT端口/描述/动作"""
    if len(row.cells) < 12:
        return None
    forward = Forward(
        id=row.attrs.get("id", "").lstrip("fr"),
        iface=row.cell(3),
        proto=row.cell(4),
        src=row.cell(5),
        src_port=row.cell(6),
        dst=row.cell(7),
        port=_port_text(row.cell(8)),
        target=row.cell(9),
        target_port=_port_text(row.cell(10)),
        name=row.cell(11),
        enabled="disabled" not in row.classes,
        associated=row.cells[2].has("fa-random"),
    )
    return forward


def _port_text(text: str) -> str:
    """列表页会把已知端口显示成 `22 (SSH)`；同步比对要的是裸端口号。"""
    head = text.strip().split(" ")[0]
    return head


def parse_rules(html: str) -> List[Forward]:
    root = dom.parse(html)
    table = dom.find_table(root, table_id="ruletable")
    if table is None:
        raise PageError("端口转发列表页里找不到 id=ruletable 的表：页面结构变了或没有权限")
    rules: List[Forward] = []
    for row in dom.table_rows(table):
        if "separator" in row.classes:
            continue
        forward = _rule_from_row(row)
        if forward and forward.get("id"):
            rules.append(forward)
    return rules


def list_rules(session: Session) -> List[Forward]:
    return parse_rules(session.get(NAT_PAGE))


def separators(session: Session) -> List[str]:
    """列表里的人工分隔符（=====ssh=====）；只读用途，用于给规则分组看上下文。"""
    root = dom.parse(session.get(NAT_PAGE))
    table = dom.find_table(root, table_id="ruletable")
    if table is None:
        return []
    names: List[str] = []
    for row in dom.table_rows(table):
        if "separator" in row.classes:
            names.append(row.cell(0).strip("= ").strip())
    return names


def find_rule(rules: List[Forward], rule_id: str) -> Forward:
    for rule in rules:
        if str(rule.get("id")) == str(rule_id):
            return rule
    available = ", ".join(str(r.get("id")) for r in rules[:20])
    raise PageError(f"找不到端口转发 id={rule_id}（现有 id: {available} …）")


# ---------------------------------------------------------------- 读单条


def get_rule(session: Session, rule_id: str) -> Forward:
    """编辑表单才是权威值：列表页只显示「WAN address」「*」这类展示态。"""
    page = session.get(f"{EDIT_PAGE}?id={rule_id}")
    root = dom.parse(page)
    form = dom.form_values(root)
    if not form.get("id"):
        raise PageError(f"id={rule_id} 的编辑页没有 id 字段：规则可能已被删除")

    forward = Forward(
        id=str(form.get("id")),
        iface=form.get("interface", ""),
        ipprotocol=form.get("ipprotocol", "inet"),
        proto=form.get("proto", ""),
        src=_any_if_empty(form.get("src", "")) if form.get("srctype") == "single" else form.get("srctype", "any"),
        src_port=_port(form, "srcbeginport"),
        dst=_dst_value(form),
        port=_port(form, "dstbeginport"),
        port_end=_port_end(form),
        target=form.get("localip", ""),
        target_port=_port(form, "localbeginport"),
        name=form.get("descr", ""),
        enabled=form.get("disabled") != "yes",
        nat_reflection=form.get("natreflection", "default") or "default",
        assoc_rule_id=form.get("associated-rule-id", ""),
        form=form,
    )
    return forward


def _any_if_empty(value: str) -> str:
    return value or "any"


def _port(form: Dict[str, str], base: str) -> str:
    """pfSense 的端口是「select + _cust 文本框」两件套：select 为 other(空值) 时以 _cust 为准。"""
    selected = form.get(base, "")
    if selected not in ("", None):
        return selected
    return form.get(f"{base}_cust", "")


def _port_end(form: Dict[str, str]) -> str:
    """单端口规则 pfSense 会把 end 也填成 begin；这里归一成空串，语义才是「不是范围」。"""
    begin = _port(form, "dstbeginport")
    end = _port(form, "dstendport")
    return "" if end == begin else end


def _dst_value(form: Dict[str, str]) -> str:
    kind = form.get("dsttype", "")
    if kind == "wanip":
        return "wanip"
    if kind == "any":
        return "any"
    if kind == "(self)":
        return "self"
    return form.get("dst", "") or kind


# ---------------------------------------------------------------- 写


def build_form(forward: Forward) -> Dict[str, str]:
    """规范化描述 → pfSense 表单字段。只负责本工具管理的字段，其余由调用方保留原值。"""
    proto = forward.get("proto") or "tcp"
    if proto not in PROTO_CHOICES:
        raise PageError(f"协议 {proto!r} 不在 {PROTO_CHOICES} 之内")

    dst = forward.get("dst") or "wanip"
    if dst in ("wanip", "any", "self"):
        dsttype, dst_value = dst, ""
    else:
        dsttype, dst_value = "single", dst

    src = forward.get("src") or "any"
    srctype, src_value = ("any", "") if src == "any" else ("single", src)

    fields = {
        "interface": forward.get("iface") or "wan",
        "ipprotocol": forward.get("ipprotocol") or "inet",
        "proto": proto,
        "srctype": srctype,
        "src": src_value,
        "srcbeginport": "",
        "srcbeginport_cust": forward.get("src_port") or "any",
        "dsttype": dsttype,
        "dst": dst_value,
        "dstbeginport": "",
        "dstbeginport_cust": str(forward.get("port") or ""),
        "dstendport": "",
        "dstendport_cust": str(forward.get("port_end") or ""),
        "localtype": "single",
        "localip": str(forward.get("target") or ""),
        "localbeginport": "",
        "localbeginport_cust": str(forward.get("target_port") or forward.get("port") or ""),
        "descr": forward.get("name") or "",
        "natreflection": forward.get("nat_reflection") or "default",
    }
    if not forward.get("enabled", True):
        fields["disabled"] = "yes"
    return fields


def _errors_from(html: str) -> List[str]:
    root = dom.parse(html)
    messages: List[str] = []
    for node in root.find_all("div"):
        if "alert-danger" in node.classes() or "alert-warning" in node.classes():
            text = node.content()
            if text:
                messages.append(text)
    return messages


def create_rule(session: Session, forward: Forward) -> str:
    before = {str(rule.get("id")) for rule in list_rules(session)}
    page = session.get(EDIT_PAGE)
    fields = build_form(forward)
    fields["filter-rule-association"] = forward.get("assoc") or "add-associated"
    fields["save"] = "Save"
    final_url, html = session.post(EDIT_PAGE, _with_csrf(page, fields))
    if EDIT_PAGE in final_url:
        detail = "; ".join(_errors_from(html)) or "表单被退回但页面没有给错误文本"
        raise PageError(f"新增端口转发失败：{detail}")

    after = list_rules(session)
    fresh = [rule for rule in after if str(rule.get("id")) not in before]
    if len(fresh) != 1:
        # 一次提交只应产生一条；数量不对说明匹配逻辑失效，宁可报错也不猜
        raise PageError(
            f"新增后无法唯一定位新规则（新增 {len(fresh)} 条）：请用 pf list 确认现场"
        )
    return str(fresh[0].get("id"))


def update_rule(session: Session, rule_id: str, forward: Forward, assoc: Optional[str] = None) -> None:
    """改规则：先读编辑表单的**全量**现值，只覆盖本工具管理的字段，避免把不认识的字段抹掉。"""
    page = session.get(f"{EDIT_PAGE}?id={rule_id}")
    values = dom.form_values(dom.parse(page))
    if not values.get("id"):
        raise PageError(f"id={rule_id} 的编辑页没有 id 字段：规则可能已被删除")
    values.update(build_form(forward))
    values["id"] = str(rule_id)
    if assoc is not None:
        if assoc == "none":
            values["associated-rule-id"] = ""
        elif assoc == "new":
            values["associated-rule-id"] = "new"
        else:
            values["associated-rule-id"] = values.get("associated-rule-id", "")
    values["save"] = "Save"
    final_url, html = session.post(f"{EDIT_PAGE}?id={rule_id}", _with_csrf(page, values))
    if EDIT_PAGE in final_url:
        detail = "; ".join(_errors_from(html)) or "表单被退回但页面没有给错误文本"
        raise PageError(f"修改端口转发 {rule_id} 失败：{detail}")


def _with_csrf(page_html: str, fields: Dict[str, str]) -> Dict[str, str]:
    payload = {key: value for key, value in fields.items() if value is not None}
    payload["__csrf_magic"] = dom.csrf_token(page_html)
    return payload


def delete_rule(session: Session, rule_id: str) -> None:
    page = session.get(NAT_PAGE)
    session.post(f"{NAT_PAGE}?act=del&id={rule_id}", _with_csrf(page, {"act": "del", "id": str(rule_id)}))
    remaining = {str(rule.get("id")) for rule in list_rules(session)}
    if str(rule_id) in remaining:
        raise PageError(f"删除端口转发 {rule_id} 未生效（规则仍在列表里）")


def toggle_rule(session: Session, rule_id: str) -> None:
    page = session.get(NAT_PAGE)
    session.post(
        f"{NAT_PAGE}?act=toggle&id={rule_id}",
        _with_csrf(page, {"act": "toggle", "id": str(rule_id)}),
    )


def set_enabled(session: Session, rule_id: str, enabled: bool) -> bool:
    """幂等启停：已经是目标状态就不动，返回 False（没变更）。"""
    rule = find_rule(list_rules(session), rule_id)
    if bool(rule.get("enabled")) == enabled:
        return False
    toggle_rule(session, rule_id)
    return True


# ---------------------------------------------------------------- 应用


def has_pending(session: Session) -> bool:
    page = session.get(NAT_PAGE)
    return any(marker in page for marker in PENDING_MARKERS)


def apply_changes(session: Session) -> bool:
    """应用 NAT 变更。返回 False 表示本来就没有待应用的改动。"""
    page = session.get(NAT_PAGE)
    if not any(marker in page for marker in PENDING_MARKERS):
        return False
    session.post(NAT_PAGE, _with_csrf(page, {"apply": "1"}))
    if has_pending(session):
        raise PageError("已提交「应用更改」但页面仍显示未应用：请到 WebGUI 手动确认 filter 是否重载失败")
    return True


# ---------------------------------------------------------------- 其它只读


def wan_address(session: Session) -> Dict[str, str]:
    """取 WAN 口地址。

    注意这页不是表格而是 `<h2>WAN接口(wan, em0)</h2>` + `<dl><dt>IPv4地址</dt><dd>…</dd></dl>`，
    按表格解析只会拿到空结果（实测踩过）。
    """
    root = dom.parse(session.get("/status_interfaces.php"))
    for panel in root.find_all("div"):
        if "panel" not in panel.classes():
            continue
        title = panel.find("h2")
        if title is None or not title.content().upper().startswith("WAN"):
            continue
        pairs = _definition_pairs(panel)
        info: Dict[str, str] = {}
        for label, value in pairs.items():
            if label.startswith("IPv4地址"):
                info["ipv4"] = _first_ipv4(value)
            elif label.startswith("IPv4网关"):
                info["gateway"] = _first_ipv4(value)
            elif label.startswith("MAC"):
                info["mac"] = value.split()[0]
            elif label == "状态":
                info["status"] = value.split()[0]
        if info:
            return info
    return {}


def _definition_pairs(node: dom.Node) -> Dict[str, str]:
    """dl 里 dt/dd 交替出现，按顺序配对（pfSense 全站的「键值块」都是这个形态）。"""
    pairs: Dict[str, str] = {}
    for dl in node.find_all("dl"):
        label = ""
        for child in dl.children:
            if child.tag == "dt":
                label = child.content()
            elif child.tag == "dd" and label:
                pairs[label] = child.content()
                label = ""
    return pairs


def _first_ipv4(text: str) -> str:
    match = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", text)
    return match.group(1) if match else text


def aliases(session: Session) -> List[Dict[str, str]]:
    """防火墙别名（IP/端口/URL 三类）：端口转发的 dst 可以直接引用它们。

    默认页只列 IP 类，`?tab=all` 才是全集——现场用端口别名做 dst 的情况更常见。
    """
    page = session.get("/firewall_aliases.php?tab=all")
    root = dom.parse(page)
    table = None
    for candidate in root.find_all("table"):
        if "别名" in candidate.content() or "Alias" in candidate.content():
            table = candidate
            break
    if table is None:
        return []
    rows: List[Dict[str, str]] = []
    for row in dom.table_rows(table):
        if len(row.cells) < 3 or not row.cell(0):
            continue
        rows.append(
            {
                "name": row.cell(0),
                "type": row.cell(1),
                "values": row.cell(2),
                "descr": row.cell(3) if len(row.cells) > 3 else "",
            }
        )
    return rows