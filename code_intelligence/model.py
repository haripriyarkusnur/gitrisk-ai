"""Language-neutral structures produced by the parsers."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Call:
    callee: str  # dotted text as written, e.g. "payment_gateway.charge"
    line: int
    args: list[str] = field(default_factory=list)
    kwargs: dict[str, str] = field(default_factory=dict)
    is_reference: bool = False  # function passed as a value rather than called


@dataclass
class Symbol:
    file: str
    qualname: str
    kind: str  # function | method | class
    start: int
    end: int
    params: list[str] = field(default_factory=list)
    complexity: int = 1
    fingerprint: str = ""  # hash of the token stream, ignoring comments and whitespace
    calls: list[Call] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)
    local_types: dict[str, str] = field(default_factory=dict)  # variable -> type name as written
    local_names: set[str] = field(default_factory=set)
    tables: set[str] = field(default_factory=set)
    removed: bool = False  # exists at the base commit only

    @property
    def id(self) -> str:
        return f"{self.file}::{self.qualname}"

    @property
    def name(self) -> str:
        return self.qualname.rsplit(".", 1)[-1]


@dataclass
class Import:
    local: str  # name bound in this file ("*" for star imports)
    module: str  # module specifier as written
    name: str | None  # imported member, None when the module itself is bound
    line: int


@dataclass
class Endpoint:
    method: str
    path: str
    handler: str  # name as written, resolved like a call
    line: int


@dataclass
class ParsedFile:
    path: str
    language: str
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    endpoints: list[Endpoint] = field(default_factory=list)
    module_calls: list[Call] = field(default_factory=list)
    trivial_lines: set[int] = field(default_factory=set)  # comments and imports
    syntax_errors: int = 0
    default_export: str | None = None

    def symbol(self, qualname: str) -> Symbol | None:
        return next((s for s in self.symbols if s.qualname == qualname), None)


def component_of(path: str) -> str:
    """A component is a source file without its extension; stable and unambiguous."""
    head, dot, _ = path.rpartition(".")
    return head if dot else path


def is_test_path(path: str) -> bool:
    parts = path.lower().split("/")
    name = parts[-1]
    return (
        any(p in {"tests", "test", "__tests__"} for p in parts[:-1])
        or name.startswith("test_")
        or name.endswith(("_test.py", ".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
        or name == "conftest.py"
    )
