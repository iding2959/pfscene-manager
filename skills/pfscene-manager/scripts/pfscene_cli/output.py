"""渲染层：表格（中文双宽）、JSON。

表格宽度按东亚宽字符算，否则规则描述里有中文时列会全部错位——现场描述几乎都是中文。
"""

import json
import unicodedata
from typing import Any, Iterable, List, Sequence

WIDE_WIDTH = ("W", "F")
MAX_COLUMN_WIDTH = 48


def display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in WIDE_WIDTH else 1 for ch in text)


def clip(text: str, limit: int = MAX_COLUMN_WIDTH) -> str:
    if display_width(text) <= limit:
        return text
    kept: List[str] = []
    width = 0
    for char in text:
        char_width = 2 if unicodedata.east_asian_width(char) in WIDE_WIDTH else 1
        if width + char_width > limit - 1:
            break
        kept.append(char)
        width += char_width
    return "".join(kept) + "…"


def pad(text: str, width: int) -> str:
    return text + " " * max(0, width - display_width(text))


def cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "on" if value else "off"
    return clip(str(value))


def table(headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    body = [[cell(value) for value in row] for row in rows]
    widths = [display_width(header) for header in headers]
    for row in body:
        for index, value in enumerate(row):
            widths[index] = max(widths[index], display_width(value))
    lines = ["  ".join(pad(header, widths[i]) for i, header in enumerate(headers))]
    lines.append("  ".join("-" * widths[i] for i in range(len(headers))))
    for row in body:
        lines.append("  ".join(pad(value, widths[i]) for i, value in enumerate(row)))
    # 行尾补的空格复制出去很难看，逐行 rstrip
    return "\n".join(line.rstrip() for line in lines)


def dump_json(value: Any) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def as_json_list(items: Iterable[dict]) -> List[dict]:
    """剔除内部字段（form 指向原始表单），保证 --json 输出可以直接喂给清单/声明式同步。"""
    cleaned = []
    for item in items:
        cleaned.append({key: value for key, value in dict(item).items() if key != "form"})
    return cleaned


def hint(message: str) -> None:
    print(f"提示: {message}", flush=True)