from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator

from tree_sitter import Node

SQL_TABLE = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+[\"'`]?([A-Za-z_][\w.]*)", re.I)
SQL_START = re.compile(r"^\W*(SELECT|INSERT|UPDATE|DELETE|WITH|MERGE)\b", re.I)


def text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node is not None and node.text else ""


def lines(node: Node) -> tuple[int, int]:
    return node.start_point[0] + 1, node.end_point[0] + 1


def walk(node: Node) -> Iterator[Node]:
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))


def fingerprint(node: Node, skip: set[int] = frozenset()) -> str:
    """Hash leaf tokens so that formatting and comment edits do not count as changes."""
    digest = hashlib.sha1(usedforsecurity=False)
    stack = [node]
    while stack:
        current = stack.pop()
        if current.type == "comment" or current.id in skip:
            continue
        if current.children:
            stack.extend(reversed(current.children))
        elif current.text and current.text.strip():
            digest.update(current.text + b"\0")
    return digest.hexdigest()


def count_errors(root: Node) -> int:
    if not root.has_error:
        return 0
    return sum(1 for n in walk(root) if n.type == "ERROR" or n.is_missing)


def sql_tables(value: str) -> set[str]:
    value = value.strip().lstrip("frbuFRBU").strip("\"'`")
    return {m.lower() for m in SQL_TABLE.findall(value)} if SQL_START.match(value) else set()


def squash(value: str, limit: int = 60) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1] + "…"
