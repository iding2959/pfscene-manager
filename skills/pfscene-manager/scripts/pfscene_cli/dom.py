"""HTML 解析（仅标准库）：够用就行的轻量 DOM。

为什么不用正则直接抠表格：pfSense 的规则行里嵌套 <a>/<i>/注释，正则版本一旦遇到
描述里带 < 或者嵌套 tbody 就会错位；而引 bs4 又违背「零依赖」。这里用 HTMLParser
建一棵最简树，再提供三个取数函数（表格 / 表单值 / CSRF token）。
"""

import re
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}

_SPACE_RE = re.compile(r"[\s\u00a0]+")


class Node:
    __slots__ = ("tag", "attrs", "children", "text")

    def __init__(self, tag: str, attrs: Optional[Dict[str, str]] = None) -> None:
        self.tag = tag
        self.attrs = attrs or {}
        self.children: List["Node"] = []
        self.text = ""

    def find_all(self, tag: str, **want: str) -> List["Node"]:
        out: List["Node"] = []
        for child in self.children:
            if child.tag == tag and all(child.attrs.get(k) == v for k, v in want.items()):
                out.append(child)
            out.extend(child.find_all(tag, **want))
        return out

    def find(self, tag: str, **want: str) -> Optional["Node"]:
        found = self.find_all(tag, **want)
        return found[0] if found else None

    def classes(self) -> List[str]:
        return (self.attrs.get("class") or "").split()

    def walk(self):
        """遍历自身与全部后代（含纯文本节点）：单元格里的图标只能这样找。"""
        yield self
        for child in self.children:
            yield from child.walk()

    def content(self) -> str:
        """元素内所有文本合并成单行（pfSense 表格单元格里大量换行/缩进，必须压平）。"""
        parts: List[str] = [self.text]
        for child in self.children:
            parts.append(child.content())
        # br 在 HTMLParser 里也是标签，这里靠尾部空格近似还原可读性
        return _SPACE_RE.sub(" ", "".join(parts)).strip()


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack: List[Node] = [self.root]

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        node = Node(tag, {k: (v or "") for k, v in attrs})
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        self.stack[-1].children.append(Node(tag, {k: (v or "") for k, v in attrs}))

    def handle_endtag(self, tag: str) -> None:
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx].tag == tag:
                del self.stack[idx:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(_text_node(data))


def _text_node(data: str) -> Node:
    node = Node("#text")
    node.text = data
    return node


def parse(html: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


# ---------------------------------------------------------------- 表格


class Cell:
    __slots__ = ("text", "colspan", "classes", "node")

    def __init__(self, node: Node) -> None:
        self.node = node
        self.text = node.content()
        self.classes = node.classes()
        try:
            self.colspan = int(node.attrs.get("colspan") or 1)
        except ValueError:
            self.colspan = 1

    def has(self, class_name: str) -> bool:
        """单元格子树里是否存在带该 class 的元素（pfSense 用 <i class="fa fa-random"> 标关联规则）。"""
        return any(class_name in node.classes() for node in self.node.walk())

    def __repr__(self) -> str:  # 便于断言/调试
        return f"Cell({self.text!r})"


class Row:
    __slots__ = ("cells", "attrs", "classes", "html")

    def __init__(self, node: Node) -> None:
        self.cells = [Cell(td) for td in node.children if td.tag in ("td", "th")]
        self.attrs = node.attrs
        self.classes = node.classes()
        self.html = node.content()

    def cell(self, index: int) -> str:
        return self.cells[index].text if index < len(self.cells) else ""


def table_rows(table: Node) -> List[Row]:
    """只取 tbody 里的 tr。

    不能「没有 tbody 就退化成全部 tr」：pfSense 里空数据表只有 thead，退化后会把表头当数据行
    （实测：DNS 主机覆盖表为空时，解析出一台叫「主机名」的主机）。
    """
    rows: List[Row] = []

    def walk(node: Node, in_head: bool) -> None:
        for child in node.children:
            if child.tag == "thead":
                continue
            if child.tag == "tr":
                if not in_head:
                    rows.append(Row(child))
                continue
            walk(child, in_head)

    walk(table, False)
    return rows


def table_headers(table: Node) -> List[str]:
    head = table.find("thead")
    if head is None:
        return []
    row = head.find("tr")
    if row is None:
        return []
    return [th.content() for th in row.children if th.tag in ("th", "td")]


def find_table(root: Node, table_id: str = "", containing: str = "") -> Optional[Node]:
    for table in root.find_all("table"):
        if table_id and table.attrs.get("id") != table_id:
            continue
        if containing and containing not in table.content():
            continue
        return table
    return None


# ---------------------------------------------------------------- 表单


def csrf_token(html: str) -> str:
    """pfSense 的 csrf-magic token：优先隐藏域（表单页），回退到 JS 变量（登录页）。"""
    match = re.search(r"name=['\"]__csrf_magic['\"]\s+value=['\"]([^'\"]+)", html)
    if match:
        return match.group(1)
    match = re.search(r'csrfMagicToken\s*=\s*"([^"]+)"', html)
    if match:
        return match.group(1)
    return ""


def form_values(root: Node) -> Dict[str, str]:
    """把一张表单里「浏览器真正会提交的值」还原成字典。

    - input[type=checkbox] 只在 checked 时出现（pfSense 用 value=yes）
    - select 取 selected 项，没有 selected 取第一项（与浏览器一致）
    - 同名多值只保留最后一个（本工具用不到多选）
    """
    values: Dict[str, str] = {}
    for node in _all_inputs(root):
        name = node.attrs.get("name")
        if not name:
            continue
        tag = node.tag
        if tag == "input":
            kind = (node.attrs.get("type") or "text").lower()
            if kind in ("checkbox", "radio"):
                # HTML 里 checked 的写法有 checked / checked="checked" / checked=""
                if "checked" in node.attrs:
                    values[name] = node.attrs.get("value", "on")
                continue
            if kind in ("submit", "button", "reset", "file", "image"):
                continue
            values[name] = node.attrs.get("value", "")
        elif tag == "textarea":
            values[name] = node.content()
        elif tag == "select":
            values[name] = _selected_option(node)
    return values


def _all_inputs(root: Node) -> List[Node]:
    out: List[Node] = []
    for node in root.children:
        if node.tag in ("input", "select", "textarea"):
            out.append(node)
        out.extend(_all_inputs(node))
    return out


def _selected_option(select: Node) -> str:
    options = [opt for opt in select.find_all("option")]
    for opt in options:
        if "selected" in opt.attrs:
            return opt.attrs.get("value", "")
    return options[0].attrs.get("value", "") if options else ""


def select_options(root: Node, name: str) -> List[Tuple[str, str]]:
    for select in root.find_all("select"):
        if select.attrs.get("name") != name:
            continue
        return [
            (opt.attrs.get("value", ""), opt.content())
            for opt in select.find_all("option")
        ]
    return []


def page_title(html: str) -> str:
    match = re.search(r"<title>([^<]*)</title>", html, re.I)
    return match.group(1).strip() if match else ""