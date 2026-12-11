"""argparse 组装：全局参数（--url/--user/--password/--json …）+ 子命令表。

全局参数既允许写在子命令前也允许写在后面。做法是主解析器给真默认值、子解析器同名参数
用 `default=SUPPRESS`——否则子解析器的默认值会把前面已经解析出来的值覆盖掉（argparse 老坑）。
"""

import argparse
from typing import List, Optional, Sequence

from . import VERSION

GLOBAL_DEST = ("url", "username", "password", "config", "timeout", "verify", "json", "verbose", "backend")


def _add_global(parser: argparse.ArgumentParser, suppress: bool = False) -> None:
    def default(value):
        return argparse.SUPPRESS if suppress else value

    parser.add_argument("--url", default=default(None), help="pfSense 地址，如 https://192.168.0.234:8442")
    parser.add_argument("--user", dest="username", default=default(None), help="WebGUI 用户名（默认 admin）")
    parser.add_argument("--password", default=default(None), help="口令；更推荐用环境变量 PFSENSE_PASS")
    parser.add_argument("--config", default=default(None), help="配置文件路径（默认 ~/.pfscene/config.json）")
    parser.add_argument("--timeout", type=float, default=default(None), help="单次请求超时秒数（默认 30）")
    parser.add_argument(
        "--verify", action="store_true", default=default(False), help="校验证书（pfSense 多为自签，默认不校验）"
    )
    parser.add_argument("--json", action="store_true", default=default(False), help="输出 JSON（可接 jq）")
    parser.add_argument("-v", "--verbose", action="store_true", default=default(False), help="打印请求细节")
    parser.add_argument(
        "--backend",
        choices=("auto", "api", "gui"),
        default=default(None),
        help="auto=有 RESTAPI 就用它，否则 WebGUI 表单（默认）",
    )


def _add_target_options(parser: argparse.ArgumentParser) -> None:
    """端口转发的高层语义参数：add/set/sync 共用，避免两处定义漂移。"""
    parser.add_argument("--port", help="外网端口，支持范围如 8000-8010")
    parser.add_argument("--port-end", help="外网端口范围终点（单独给也可）")
    parser.add_argument("--target", help="内网目标 IP 或主机名（主机名走 ARP/租约/DNS 覆盖反查）")
    parser.add_argument("--target-port", help="内网端口（缺省与外网端口相同）")
    parser.add_argument("--proto", choices=("tcp", "udp", "tcp/udp", "any"), help="协议（默认 tcp）")
    parser.add_argument("--iface", help="外网接口（默认 wan）")
    parser.add_argument("--dst", help="目标地址：wanip(默认) / any / 具体 IP / 别名")
    parser.add_argument("--src", help="允许的源地址（默认 any）")
    parser.add_argument("--desc", help="描述（声明式同步的匹配键，强烈建议填）")
    parser.add_argument("--nat-reflection", choices=("default", "enable", "purenat", "disable"), help="NAT 反射策略")
    parser.add_argument("--no-assoc", action="store_true", help="不生成关联放行规则（filter-rule-association=none）")
    parser.add_argument("--pass-rule", action="store_true", help="把关联规则设为 pass（多 WAN 少用）")
    parser.add_argument("--apply", action="store_true", help="写完后立刻应用更改（重载 filter）")
    parser.add_argument("--dry-run", action="store_true", help="只打印将提交的表单字段，不落库")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pfscene",
        description=f"pfSense 管理 CLI v{VERSION}（REST API / WebGUI 表单双后端，仅标准库）",
        epilog="示例: pfscene pf list | pfscene pf add --port 25565 --target 192.168.1.52 --desc 游戏服",
    )
    _add_global(parser)
    parser.add_argument("--version", action="version", version=f"pfscene {VERSION}")

    groups = parser.add_subparsers(dest="group", metavar="<命令组>")

    # ---------------------------------------------------------------- pf
    pf = groups.add_parser("pf", parents=[], help="端口转发（Firewall → NAT → Port Forward）")
    _add_global(pf, suppress=True)
    pf_actions = pf.add_subparsers(dest="action", metavar="<动作>")

    p = pf_actions.add_parser("list", help="列出全部端口转发")
    _add_global(p, suppress=True)
    p.add_argument("--search", help="按描述/目标/端口子串过滤")
    p.add_argument("--state", choices=("enabled", "disabled"), help="只看启用/停用")

    p = pf_actions.add_parser("get", help="看单条规则的完整字段")
    _add_global(p, suppress=True)
    p.add_argument("id", help="规则 id")

    p = pf_actions.add_parser("add", help="新增端口转发")
    _add_global(p, suppress=True)
    _add_target_options(p)
    p.add_argument("--disabled", action="store_true", help="建成后先停用")

    p = pf_actions.add_parser("set", help="修改端口转发（只改给了的参数）")
    _add_global(p, suppress=True)
    _add_target_options(p)
    p.add_argument("id", help="规则 id")
    p.add_argument("--enable", action="store_true", help="顺手启用")
    p.add_argument("--disable", action="store_true", help="顺手停用")

    p = pf_actions.add_parser("del", help="删除端口转发（必须 --yes）")
    _add_global(p, suppress=True)
    p.add_argument("ids", nargs="+", help="规则 id，可多个")
    p.add_argument("--yes", action="store_true", help="确认删除")
    p.add_argument("--apply", action="store_true", help="删完立刻应用更改")

    for name, text in (("enable", "启用规则"), ("disable", "停用规则")):
        p = pf_actions.add_parser(name, help=text)
        _add_global(p, suppress=True)
        p.add_argument("ids", nargs="+", help="规则 id，可多个")
        p.add_argument("--apply", action="store_true", help="改完立刻应用更改")

    p = pf_actions.add_parser("apply", help="应用待生效的 NAT 变更（重载 filter）")
    _add_global(p, suppress=True)

    p = pf_actions.add_parser("export", help="导出为声明式 JSON 清单")
    _add_global(p, suppress=True)
    p.add_argument("--file", help="写入文件（缺省打印到 stdout）")
    p.add_argument("--iface", default="wan", help="清单里记录的默认接口")

    p = pf_actions.add_parser("diff", help="对比清单与现场")
    _add_global(p, suppress=True)
    p.add_argument("--file", required=True, help="清单文件")

    p = pf_actions.add_parser("sync", help="按清单收敛现场（新增/更新，--prune 才删）")
    _add_global(p, suppress=True)
    p.add_argument("--file", required=True, help="清单文件")
    p.add_argument("--prune", action="store_true", help="删除清单外且带 prune 前缀的受管规则")
    p.add_argument("--yes", action="store_true", help="删除时确认")
    p.add_argument("--apply", action="store_true", help="收敛完立刻应用更改")
    p.add_argument("--dry-run", action="store_true", help="只打印计划")

    # ---------------------------------------------------------------- 只读工具
    p = groups.add_parser("health", help="连通性 + 版本 + 待应用状态一览")
    _add_global(p, suppress=True)

    p = groups.add_parser("wan", help="WAN 口地址/网关")
    _add_global(p, suppress=True)

    p = groups.add_parser("hosts", help="内网主机索引（ARP/租约/静态映射/DNS 覆盖）")
    _add_global(p, suppress=True)
    p.add_argument("--search", help="按主机名/IP/描述过滤")

    p = groups.add_parser("aliases", help="防火墙别名（端口/地址）")
    _add_global(p, suppress=True)

    p = groups.add_parser("sep", help="端口转发列表里的分隔符（只读）")
    _add_global(p, suppress=True)

    p = groups.add_parser("api", help="逃生口：直接调 REST API（需已装 pfSense-pkg-RESTAPI）")
    _add_global(p, suppress=True)
    p.add_argument("method", help="GET / POST / PATCH / DELETE")
    p.add_argument("path", help="如 /firewall/nat/port_forwards（自动补 /api/v2 前缀）")
    p.add_argument("--data", help="JSON 请求体")

    p = groups.add_parser("raw", help="逃生口：直接 GET/POST 任意 GUI 页面")
    _add_global(p, suppress=True)
    p.add_argument("--get", metavar="PATH", help="GET 一个 GUI 路径，输出 HTML")
    p.add_argument("--post", metavar="PATH", help="POST 一个 GUI 路径，自动带 CSRF")
    p.add_argument("--data", action="append", default=[], metavar="K=V", help="POST 字段，可重复")
    p.add_argument("--out", help="把响应写到文件")

    return parser


def fill_defaults(args: argparse.Namespace) -> argparse.Namespace:
    """把被 SUPPRESS 掉的全局参数补回来，保证每个 handler 都能直接读 args.json 等。"""
    for dest in GLOBAL_DEST:
        if not hasattr(args, dest):
            setattr(args, dest, False if dest in ("json", "verbose", "verify") else None)
    return args
