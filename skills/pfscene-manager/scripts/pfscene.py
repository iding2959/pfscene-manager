#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pfSense 管理 CLI（仅标准库，Python 3.9+）。

入口只做三件事：解析参数、按优先级装配配置、把异常翻译成退出码。实现按职责拆在
pfscene_cli/ 下（单文件 ≤ 500 行），Agent 只需要读它真正要改的那一个。

常用示例：
    export PFSENSE_URL=https://192.168.0.234:8442 PFSENSE_PASS=***
    python3 pfscene.py health
    python3 pfscene.py pf list
    python3 pfscene.py pf add --port 25565 --target 192.168.1.52 --desc 游戏服 --apply
    python3 pfscene.py pf export --file forwards.json
    python3 pfscene.py pf diff --file forwards.json
"""

import os
import sys
from typing import Optional, Sequence

from pfscene_cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, PfError, UsageError
from pfscene_cli.cli import build_parser, fill_defaults
from pfscene_cli.commands import HANDLERS
from pfscene_cli.config import resolve_config


def force_utf8() -> None:
    """Windows 控制台/重定向时中文可能按 GBK 写失败，这里只做尽力而为的修正。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            pass


def silence_stdout() -> None:
    """管道对端关掉后，解释器退出刷缓冲会再报 BrokenPipe 并改坏退出码。"""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except (OSError, ValueError):
        pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    force_utf8()
    parser = build_parser()
    args = fill_defaults(parser.parse_args(list(sys.argv[1:] if argv is None else argv)))

    handler = HANDLERS.get((args.group, getattr(args, "action", None)))
    if handler is None:
        parser.print_help()
        return EXIT_USAGE

    try:
        cfg = resolve_config(args)
        return handler(cfg, args) or EXIT_OK
    except UsageError as exc:
        print(f"参数错误: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except PfError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        silence_stdout()
        return EXIT_OK
    finally:
        # 对端（head/jq）提前关闭时，解释器退出阶段刷缓冲会再抛一次 BrokenPipe，
        # 那个异常没人接，会在 stderr 打出 "Exception ignored"。主动收尾更干净。
        try:
            sys.stdout.flush()
        except BrokenPipeError:
            silence_stdout()


if __name__ == "__main__":
    sys.exit(main())