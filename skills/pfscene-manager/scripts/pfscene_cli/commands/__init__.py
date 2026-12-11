"""子命令实现登记表：cli.py 只管参数，main() 只按 (group, action) 查这张表。"""

from . import misc, pf

# (group, action) -> handler；action 为 None 的是一次性命令（health/hosts/raw…）
HANDLERS = {
    ("pf", "list"): pf.cmd_list,
    ("pf", "get"): pf.cmd_get,
    ("pf", "add"): pf.cmd_add,
    ("pf", "set"): pf.cmd_set,
    ("pf", "del"): pf.cmd_del,
    ("pf", "enable"): pf.cmd_enable,
    ("pf", "disable"): pf.cmd_disable,
    ("pf", "apply"): pf.cmd_apply,
    ("pf", "export"): pf.cmd_export,
    ("pf", "diff"): pf.cmd_diff,
    ("pf", "sync"): pf.cmd_sync,
    ("health", None): misc.cmd_health,
    ("wan", None): misc.cmd_wan,
    ("hosts", None): misc.cmd_hosts,
    ("aliases", None): misc.cmd_aliases,
    ("api", None): misc.cmd_api,
    ("sep", None): misc.cmd_sep,
    ("raw", None): misc.cmd_raw,
}

__all__ = ["HANDLERS"]