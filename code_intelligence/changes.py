"""Turn two versions of the changed files into structured change facts (FR-002)."""

from __future__ import annotations

import difflib
from dataclasses import asdict, dataclass, field

from code_intelligence.model import ParsedFile, Symbol, is_test_path
from code_intelligence.parsers import NON_CODE, extension, is_supported, parse


@dataclass
class ChangedFile:
    """A file in the pull request with its contents at the merge base and at the head commit."""

    path: str
    status: str  # added | modified | removed | renamed
    additions: int = 0
    deletions: int = 0
    previous_path: str | None = None
    base_source: str | None = None
    head_source: str | None = None


@dataclass
class SymbolChange:
    id: str
    file: str
    name: str
    kind: str
    change: str  # added | modified | removed | moved
    start: int
    end: int
    changed_lines: list[list[int]] = field(default_factory=list)
    complexity: int = 1
    complexity_before: int | None = None
    params_added: list[str] = field(default_factory=list)
    params_removed: list[str] = field(default_factory=list)
    call_changes: list[str] = field(default_factory=list)
    is_test: bool = False


@dataclass
class ChangeSet:
    files: list[dict] = field(default_factory=list)
    symbols: list[SymbolChange] = field(default_factory=list)
    module_changes: list[dict] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    base_files: dict[str, ParsedFile] = field(default_factory=dict)
    head_files: dict[str, ParsedFile] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "files": self.files,
            "symbols": [asdict(s) for s in self.symbols],
            "module_changes": self.module_changes,
        }


def analyze_changes(files: list[ChangedFile]) -> ChangeSet:
    out = ChangeSet()
    for file in files:
        supported = is_supported(file.path)
        out.files.append(
            {
                "path": file.path,
                "previous_path": file.previous_path,
                "status": file.status,
                "additions": file.additions,
                "deletions": file.deletions,
                "analyzed": supported,
                "is_test": is_test_path(file.path),
            }
        )
        if not supported:
            if extension(file.path) not in NON_CODE:
                out.limitations.append(f"{file.path}: unsupported file type, its impact was not analyzed.")
            continue
        if file.base_source is None and file.head_source is None:
            out.limitations.append(f"{file.path}: contents unavailable, the file was not analyzed.")
            out.files[-1]["analyzed"] = False
            continue
        old_path = file.previous_path or file.path
        base = parse(old_path, file.base_source) if file.base_source is not None and is_supported(old_path) else None
        head = parse(file.path, file.head_source) if file.head_source is not None else None
        for parsed, label in ((base, "base"), (head, "head")):
            if parsed is not None and parsed.syntax_errors:
                out.limitations.append(
                    f"{parsed.path}: {parsed.syntax_errors} syntax error(s) at the {label} commit; "
                    "results for this file may be incomplete."
                )
        if base is not None:
            out.base_files[old_path] = base
        if head is not None:
            out.head_files[file.path] = head
        _compare(file, base, head, out)
    _mark_moves(out)
    return out


def _compare(file: ChangedFile, base: ParsedFile | None, head: ParsedFile | None, out: ChangeSet) -> None:
    before = {s.qualname: s for s in base.symbols} if base else {}
    after = {s.qualname: s for s in head.symbols} if head else {}
    ranges = _changed_ranges(file.base_source or "", file.head_source or "") if head else []

    for name, symbol in after.items():
        old = before.get(name)
        if old is None:
            out.symbols.append(_change(symbol, "added", ranges))
        elif old.fingerprint != symbol.fingerprint:
            # A class whose only edits are inside its methods is reported through those methods.
            if symbol.kind == "class" and not _class_body_changed(old, symbol, base, head, ranges):
                continue
            change = _change(symbol, "modified", ranges)
            change.complexity_before = old.complexity
            change.params_added = [p for p in symbol.params if p not in old.params]
            change.params_removed = [p for p in old.params if p not in symbol.params]
            change.call_changes = _call_changes(old, symbol)
            out.symbols.append(change)
    for name, symbol in before.items():
        if name not in after:
            out.symbols.append(_change(symbol, "removed", []))

    if head is not None and base is not None:
        covered = {n for s in head.symbols for n in range(s.start, s.end + 1)} | head.trivial_lines
        source = (file.head_source or "").splitlines()
        loose = [
            n for start, end in ranges for n in range(start, end + 1)
            if n not in covered and n <= len(source) and source[n - 1].strip()
        ]
        if loose:
            out.module_changes.append({"file": file.path, "lines": _group(loose)})


def _class_body_changed(old: Symbol, new: Symbol, base: ParsedFile, head: ParsedFile, ranges: list) -> bool:
    if old.bases != new.bases:
        return True
    members = [s for s in head.symbols if s.qualname.startswith(new.qualname + ".")]
    covered = {n for s in members for n in range(s.start, s.end + 1)} | head.trivial_lines
    return any(
        n not in covered and new.start <= n <= new.end for start, end in ranges for n in range(start, end + 1)
    )


def _change(symbol: Symbol, kind: str, ranges: list[tuple[int, int]]) -> SymbolChange:
    return SymbolChange(
        id=symbol.id,
        file=symbol.file,
        name=symbol.qualname,
        kind=symbol.kind,
        change=kind,
        start=symbol.start,
        end=symbol.end,
        changed_lines=[
            [max(a, symbol.start), min(b, symbol.end)] for a, b in ranges if a <= symbol.end and b >= symbol.start
        ],
        complexity=symbol.complexity,
        is_test=is_test_path(symbol.file),
    )


def _changed_ranges(base: str, head: str) -> list[tuple[int, int]]:
    """Line ranges (1-based, inclusive) at head that differ. Pure deletions map to the next line."""
    matcher = difflib.SequenceMatcher(None, base.splitlines(), head.splitlines())
    return [(j1 + 1, max(j2, j1 + 1)) for tag, _, _, j1, j2 in matcher.get_opcodes() if tag != "equal"]


def _group(numbers: list[int]) -> list[list[int]]:
    groups: list[list[int]] = []
    for n in numbers:
        if groups and n == groups[-1][1] + 1:
            groups[-1][1] = n
        else:
            groups.append([n, n])
    return groups


def _call_changes(old: Symbol, new: Symbol) -> list[str]:
    def index(symbol: Symbol) -> dict[str, list]:
        calls: dict[str, list] = {}
        for call in symbol.calls:
            if not call.is_reference:
                calls.setdefault(call.callee, []).append(call)
        return calls

    before, after, notes = index(old), index(new), []
    for callee in after.keys() - before.keys():
        notes.append(f"now calls {callee}()")
    for callee in before.keys() - after.keys():
        notes.append(f"no longer calls {callee}()")
    for callee in before.keys() & after.keys():
        for a, b in zip(before[callee], after[callee], strict=False):
            for key in b.kwargs.keys() - a.kwargs.keys():
                notes.append(f"{callee}(): argument {key}={b.kwargs[key]} added")
            for key in a.kwargs.keys() - b.kwargs.keys():
                notes.append(f"{callee}(): argument {key} removed")
            for key in a.kwargs.keys() & b.kwargs.keys():
                if a.kwargs[key] != b.kwargs[key]:
                    notes.append(f"{callee}(): argument {key} changed from {a.kwargs[key]} to {b.kwargs[key]}")
            if a.args != b.args:
                notes.append(f"{callee}(): positional arguments changed")
    return sorted(set(notes))


def _mark_moves(out: ChangeSet) -> None:
    """A symbol removed from one file and added unchanged to another was moved, not rewritten."""
    prints = {s.id: s.fingerprint for f in out.head_files.values() for s in f.symbols}
    added = {(s.name, prints.get(s.id)): s for s in out.symbols if s.change == "added"}
    old_prints = {s.id: s.fingerprint for f in out.base_files.values() for s in f.symbols}
    for symbol in out.symbols:
        if symbol.change == "removed" and (match := added.get((symbol.name, old_prints.get(symbol.id)))):
            match.change = "moved"
