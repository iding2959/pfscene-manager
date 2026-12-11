"""`pf` 动作：端口转发的新增/修改/删除/启停/应用/清单同步。

高层语义在这里落地（参数 → Forward），页面/接口细节分别留在 nat.py（GUI 表单）与
nat_api.py（REST API）。本文件对两者一视同仁，只认 `backend.Xxx()`。
"""

from typing import Any, Optional, Tuple

from .. import EXIT_OK, PageError, UsageError
from .. import hosts as host_index
from .. import output, spec
from ..backend import Backend, gui_session, open_backend
from ..config import Config
from ..nat import Forward

ASSOC_DEFAULT = "add-associated"


# ---------------------------------------------------------------- 参数 → Forward


def _split_port(port: str) -> Tuple[str, str]:
    text = (port or "").strip()
    if "-" in text:
        begin, _, end = text.partition("-")
        return begin.strip(), end.strip()
    return text, ""


def _split_target(target: str) -> Tuple[str, str]:
    """`--target 192.168.1.52:22` 这种写法很自然，顺手支持；非数字端口不猜。"""
    text = (target or "").strip()
    if ":" in text:
        host, _, port = text.rpartition(":")
        if port.isdigit():
            return host, port
    return text, ""


def _forward_from_args(args: Any, cfg: Config, base: Optional[Forward] = None) -> Forward:
    forward = Forward(base or {})
    forward.setdefault("iface", "wan")
    forward.setdefault("proto", "tcp")
    forward.setdefault("src", "any")
    forward.setdefault("dst", "wanip")
    forward.setdefault("enabled", True)
    forward.setdefault("assoc", ASSOC_DEFAULT)
    forward.setdefault("port_end", "")
    forward.setdefault("target_port", "")

    if args.port:
        port, port_end = _split_port(args.port)
        forward["port"] = port
        forward["port_end"] = port_end
    if args.port_end:
        forward["port_end"] = args.port_end
    if args.proto:
        forward["proto"] = args.proto
    if args.iface:
        forward["iface"] = args.iface
    if args.dst:
        forward["dst"] = args.dst
    if args.src:
        forward["src"] = args.src
    if args.desc is not None:
        forward["name"] = args.desc
    if args.nat_reflection:
        forward["nat_reflection"] = args.nat_reflection
    if args.no_assoc:
        forward["assoc"] = "none"
    elif args.pass_rule:
        forward["assoc"] = "pass"

    if args.target:
        host, port = _split_target(args.target)
        forward["target"] = host_index.resolve(gui_session(cfg), host)
        if port and not args.target_port:
            forward["target_port"] = port
    if args.target_port:
        forward["target_port"] = args.target_port
    if not forward.get("target_port"):
        forward["target_port"] = forward.get("port", "")
    return forward


def _validate(forward: Forward) -> None:
    if not str(forward.get("port") or "").strip():
        raise UsageError("缺少 --port（外网端口）")
    if not str(forward.get("target") or "").strip():
        raise UsageError("缺少 --target（内网目标 IP 或主机名）")


def _dry_run(forward: Forward, backend: Backend) -> int:
    if backend.name == "api":
        from ..nat_api import _body  # noqa: WPS433 —— 内部函数，仅用于展示将要提交的 JSON

        output.dump_json(_body(forward, include_assoc=True))
        output.hint("--dry-run：以上是准备 POST 给 /api/v2/firewall/nat/port_forward 的 JSON，未提交")
        return EXIT_OK
    from ..nat import build_form

    fields = build_form(forward)
    fields["filter-rule-association"] = forward.get("assoc", ASSOC_DEFAULT)
    output.dump_json(fields)
    output.hint("--dry-run：以上是准备提交给 firewall_nat_edit.php 的字段，未落库")
    return EXIT_OK


# ---------------------------------------------------------------- list / get


def cmd_list(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    rules = backend.list_rules()
    if args.search:
        needle = args.search.lower()
        rules = [
            rule for rule in rules
            if needle in " ".join(
                str(rule.get(key, "")) for key in ("name", "target", "port", "target_port", "dst")
            ).lower()
        ]
    if args.state:
        want = args.state == "enabled"
        rules = [rule for rule in rules if bool(rule.get("enabled")) == want]

    if args.json:
        output.dump_json(output.as_json_list(rules))
        return EXIT_OK
    if not rules:
        print("没有匹配的端口转发")
        return EXIT_OK

    rows = [
        [
            rule.get("id"),
            rule.get("iface"),
            rule.get("proto"),
            rule.get("port"),
            rule.get("target"),
            rule.get("target_port"),
            "启用" if rule.get("enabled") else "停用",
            "关联" if rule.get("associated") else "-",
            rule.get("name"),
        ]
        for rule in rules
    ]
    print(output.table(["ID", "接口", "协议", "外网端口", "目标", "内网端口", "状态", "过滤规则", "描述"], rows))
    print(f"\n共 {len(rules)} 条（后端 {backend.name}）")
    if backend.has_pending():
        output.hint("有未应用的 NAT 变更：pfscene pf apply")
    return EXIT_OK


def cmd_get(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    forward = backend.get_rule(args.id)
    data = {key: value for key, value in dict(forward).items() if key != "form"}
    if args.json:
        output.dump_json(data)
        return EXIT_OK
    print(output.table(["字段", "值"], [[key, value] for key, value in data.items()]))
    return EXIT_OK


# ---------------------------------------------------------------- add / set


def cmd_add(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    forward = _forward_from_args(args, cfg)
    _validate(forward)
    if args.disabled:
        forward["enabled"] = False
    if args.dry_run:
        return _dry_run(forward, backend)

    rule_id = backend.create_rule(forward)
    span = _port_label(forward)
    print(
        f"已新增端口转发 id={rule_id}: {forward.get('iface')}/{forward.get('proto')} "
        f"{span} -> {forward.get('target')}:{forward.get('target_port')}"
    )
    if not forward.get("name"):
        output.hint("没有 --desc：以后用声明式 sync 时这条规则没有匹配键")
    return _finish(backend, args.apply)


def cmd_set(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    existing = backend.get_rule(args.id)
    forward = _forward_from_args(args, cfg, base=existing)
    if args.dry_run:
        return _dry_run(forward, backend)

    backend.update_rule(args.id, forward)
    print(f"已更新端口转发 id={args.id}")
    if args.enable or args.disable:
        backend.set_enabled(args.id, bool(args.enable))
        print(f"已{'启用' if args.enable else '停用'} id={args.id}")
    return _finish(backend, args.apply)


def cmd_del(cfg: Config, args: Any) -> int:
    if not args.yes:
        raise UsageError("删除端口转发必须先加 --yes（会连带删除关联的过滤规则）")
    backend = open_backend(cfg, cfg.backend)
    for rule_id in args.ids:
        backend.delete_rule(rule_id)
        print(f"已删除端口转发 id={rule_id}")
    return _finish(backend, args.apply)


# ---------------------------------------------------------------- enable / disable / apply


def cmd_enable(cfg: Config, args: Any) -> int:
    return _set_state(cfg, args, True)


def cmd_disable(cfg: Config, args: Any) -> int:
    return _set_state(cfg, args, False)


def _set_state(cfg: Config, args: Any, enabled: bool) -> int:
    backend = open_backend(cfg, cfg.backend)
    changed = 0
    for rule_id in args.ids:
        if backend.set_enabled(rule_id, enabled):
            changed += 1
            print(f"id={rule_id} -> {'启用' if enabled else '停用'}")
        else:
            print(f"id={rule_id} 已是{'启用' if enabled else '停用'}状态，跳过")
    if changed:
        return _finish(backend, args.apply)
    return EXIT_OK


def cmd_apply(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    if backend.apply_changes():
        print(f"已应用 NAT 变更（filter 已重载，后端 {backend.name}）")
    else:
        print("没有待应用的 NAT 变更")
    return EXIT_OK


def _finish(backend: Backend, apply: bool) -> int:
    if apply:
        backend.apply_changes()
        print(f"已应用更改（filter 已重载，后端 {backend.name}）")
    else:
        output.hint("规则已提交但未生效：加 --apply 或执行 pfscene pf apply")
    return EXIT_OK


def _port_label(forward: Forward) -> str:
    """范围端口的提示要写全，否则「38097 -> …」看起来像单端口。"""
    end = forward.get("port_end")
    return f"{forward.get('port')}-{end}" if end else str(forward.get("port") or "")


# ---------------------------------------------------------------- 声明式


def cmd_export(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    rules = backend.list_rules()
    data = spec.export(rules, iface=args.iface)
    text = spec.dump(data)
    if args.file:
        with open(args.file, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
        print(f"已导出 {len(data['forwards'])} 条到 {args.file}（后端 {backend.name}）")
        skipped = spec.unnamed_count(rules)
        if skipped:
            output.hint(f"{skipped} 条规则没有描述，导出时已跳过（清单用描述做匹配键）")
    else:
        print(text)
    return EXIT_OK


def cmd_diff(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    data = spec.load(args.file)
    plan = spec.diff(data, backend.list_rules())

    if args.json:
        output.dump_json(
            {
                "add": [dict(item) for item in plan["add"]],
                "update": [
                    {
                        "id": item["rule"].get("id"),
                        "name": item["want"].name,
                        "changes": [
                            {"field": field, "current": old, "wanted": new}
                            for field, old, new in item["changes"]
                        ],
                    }
                    for item in plan["update"]
                ],
                "orphan": [dict(item) for item in plan["orphan"]],
            }
        )
        return EXIT_OK

    lines = spec.describe_plan(plan)
    if not lines:
        print("现场与清单一致")
        return EXIT_OK
    print("\n".join(lines))
    print(f"\n计划: 新增 {len(plan['add'])} / 更新 {len(plan['update'])} / 清单外 {len(plan['orphan'])}")
    return EXIT_OK


def cmd_sync(cfg: Config, args: Any) -> int:
    backend = open_backend(cfg, cfg.backend)
    data = spec.load(args.file)
    plan = spec.diff(data, backend.list_rules())

    lines = spec.describe_plan(plan)
    if not lines:
        print("现场与清单一致，无需变更")
        return EXIT_OK
    print("\n".join(lines))
    print(f"\n计划: 新增 {len(plan['add'])} / 更新 {len(plan['update'])} / 删除 {len(plan['orphan'])}")
    if args.dry_run:
        output.hint("--dry-run：未提交任何变更")
        return EXIT_OK

    if plan["orphan"]:
        if not args.prune:
            raise PageError("存在清单外的受管规则：确认要删就加 --prune，否则先把它们写进清单")
        if not args.yes:
            raise UsageError("删除清单外规则需要 --yes")

    for forward in plan["add"]:
        rule_id = backend.create_rule(_resolved(cfg, forward))
        print(f"+ 新增 id={rule_id} {forward.name}")
    for item in plan["update"]:
        backend.update_rule(str(item["rule"].get("id")), _resolved(cfg, item["want"]))
        print(f"~ 更新 id={item['rule'].get('id')} {item['want'].name}")
    for rule in plan["orphan"]:
        backend.delete_rule(str(rule.get("id")))
        print(f"- 删除 id={rule.get('id')} {rule.name}")
    return _finish(backend, args.apply)


def _resolved(cfg: Config, forward: Forward) -> Forward:
    """清单里的 target 允许写主机名，落地前统一解析成 IP（ARP/租约/DNS 覆盖）。"""
    target = str(forward.get("target") or "")
    if target and not host_index.is_ipv4(target):
        forward["target"] = host_index.resolve(gui_session(cfg), target)
    return forward