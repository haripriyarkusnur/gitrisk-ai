from __future__ import annotations

from code_intelligence.model import ParsedFile
from code_intelligence.parsers.python import parse_python
from code_intelligence.parsers.typescript import parse_typescript

PARSERS = {".py": parse_python, ".ts": parse_typescript, ".tsx": parse_typescript}
# Not source code: changing these is not an "unsupported language" limitation.
NON_CODE = {".md", ".rst", ".txt", ".png", ".jpg", ".svg", ".gif", ".ico", ".lock"}


def extension(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""


def is_supported(path: str) -> bool:
    return extension(path) in PARSERS


def parse(path: str, source: str) -> ParsedFile:
    parsed = PARSERS[extension(path)](path, source)
    # Overloads and property setters repeat a name; keep each one separately comparable.
    seen: dict[str, int] = {}
    for symbol in sorted(parsed.symbols, key=lambda s: s.start):
        seen[symbol.qualname] = count = seen.get(symbol.qualname, 0) + 1
        if count > 1:
            symbol.qualname = f"{symbol.qualname}#{count}"
    return parsed
