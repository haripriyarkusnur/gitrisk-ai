"""Build a repository dependency graph from parsed files (FR-003).

Every edge carries its provenance:
  observed - resolved through imports, lexical scope, `self`, or a declared/constructed local type
  inferred - matched only because a method name is unique in the repository
Nothing in the graph comes from an LLM.
"""

from __future__ import annotations

import posixpath
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field

from code_intelligence.model import Call, ParsedFile, Symbol, component_of, is_test_path

OBSERVED, INFERRED = "observed", "inferred"
# Method names too generic for unique-name matching to mean anything.
GENERIC = {
    "get", "set", "add", "put", "pop", "run", "call", "close", "open", "read", "write", "send", "update", "delete",
    "create", "save", "load", "items", "keys", "values", "append", "extend", "join", "split", "format", "copy",
    "map", "filter", "find", "then", "catch", "push", "execute", "commit", "encode", "decode", "strip", "start", "stop",
}


@dataclass
class Node:
    id: str
    kind: str  # function | method | class | module | endpoint | table
    name: str
    file: str | None = None
    line: int | None = None
    component: str | None = None
    is_test: bool = False
    removed: bool = False


@dataclass
class Edge:
    """`source` depends on `target`."""

    source: str
    target: str
    kind: str  # calls | references | imports | inherits | constructs | handles | queries
    provenance: str
    line: int | None = None


@dataclass
class Graph:
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: dict[tuple[str, str, str], Edge] = field(default_factory=dict)
    unresolved_calls: int = 0
    resolved_calls: int = 0

    def add(self, source: str, target: str, kind: str, provenance: str, line: int | None = None) -> None:
        if source == target:
            return
        existing = self.edges.get((source, target, kind))
        if existing is None or (existing.provenance == INFERRED and provenance == OBSERVED):
            self.edges[(source, target, kind)] = Edge(source, target, kind, provenance, line)

    def dependents(self) -> dict[str, list[Edge]]:
        index: dict[str, list[Edge]] = defaultdict(list)
        for edge in self.edges.values():
            index[edge.target].append(edge)
        return index

    def to_dict(self) -> dict:
        return {"nodes": [asdict(n) for n in self.nodes.values()], "edges": [asdict(e) for e in self.edges.values()]}


def build_graph(files: Iterable[ParsedFile]) -> Graph:
    return _Builder(list(files)).build()


class _Builder:
    def __init__(self, files: list[ParsedFile]):
        self.files = {f.path: f for f in files}
        self.graph = Graph()
        self.symbols = {f.path: {s.qualname: s for s in f.symbols} for f in files}
        self.imports = {f.path: {i.local: i for i in f.imports if i.local not in {"", "*"}} for f in files}
        self.python_modules = self._index_python_modules()
        self.methods: dict[tuple[str, str], list[Symbol]] = defaultdict(list)
        for file in files:
            for symbol in file.symbols:
                if symbol.kind == "method":
                    self.methods[(file.language, symbol.name)].append(symbol)

    def build(self) -> Graph:
        graph = self.graph
        for file in self.files.values():
            graph.nodes[file.path] = Node(
                file.path, "module", file.path, file.path, 1, component_of(file.path), is_test_path(file.path)
            )
            for s in file.symbols:
                graph.nodes[s.id] = Node(
                    s.id, s.kind, s.qualname, s.file, s.start, component_of(s.file), is_test_path(s.file), s.removed
                )
        for file in self.files.values():
            self._file_edges(file)
        return graph

    def _file_edges(self, file: ParsedFile) -> None:
        graph = self.graph
        for item in file.imports:
            for target in self._import_targets(file, item):
                graph.add(file.path, target, "imports", OBSERVED, item.line)
        for call in file.module_calls:
            self._link(file, None, call)
        for symbol in file.symbols:
            if symbol.removed:
                continue
            for call in symbol.calls:
                self._link(file, symbol, call)
            for base in symbol.bases:
                target = self._resolve(file, None, base)
                if target is not None and target[0].kind == "class":
                    graph.add(symbol.id, target[0].id, "inherits", OBSERVED, symbol.start)
            if symbol.kind == "class":
                for ctor in ("__init__", "constructor"):
                    if (found := self.symbols[file.path].get(f"{symbol.qualname}.{ctor}")) is not None:
                        graph.add(symbol.id, found.id, "constructs", OBSERVED, found.start)
            for table in symbol.tables:
                node_id = f"table:{table}"
                graph.nodes.setdefault(node_id, Node(node_id, "table", table))
                graph.add(symbol.id, node_id, "queries", OBSERVED, symbol.start)
        for endpoint in file.endpoints:
            node_id = f"endpoint:{endpoint.method} {endpoint.path} ({file.path})"
            graph.nodes[node_id] = Node(
                node_id, "endpoint", f"{endpoint.method} {endpoint.path}", file.path, endpoint.line,
                component_of(file.path), is_test_path(file.path),
            )
            handler = self.symbols[file.path].get(endpoint.handler)
            target = (handler, OBSERVED) if handler else self._resolve(file, None, endpoint.handler)
            if target is not None:
                graph.add(node_id, target[0].id, "handles", OBSERVED, endpoint.line)

    def _link(self, file: ParsedFile, scope: Symbol | None, call: Call) -> None:
        target = self._resolve(file, scope, call.callee)
        if target is None:
            self.graph.unresolved_calls += not call.is_reference
            return
        symbol, provenance = target
        if call.is_reference and provenance == INFERRED:
            return
        self.graph.resolved_calls += not call.is_reference
        source = scope.id if scope else file.path
        self.graph.add(source, symbol.id, "references" if call.is_reference else "calls", provenance, call.line)

    # --- name resolution -------------------------------------------------------------------------

    def _resolve(self, file: ParsedFile, scope: Symbol | None, name: str) -> tuple[Symbol, str] | None:
        head, *rest = name.split(".")
        symbols = self.symbols[file.path]

        if head in {"self", "cls", "this"} and scope is not None:
            owner = symbols.get(scope.qualname.rsplit(".", 1)[0])
            while owner is not None and owner.kind != "class":
                parent = owner.qualname.rpartition(".")[0]
                owner = symbols.get(parent) if parent else None
            if owner is not None and len(rest) == 1:
                if (found := self._member(owner, rest[0])) is not None:
                    return found, OBSERVED
            return self._by_unique_name(file, rest)

        if scope is not None:
            # Enclosing functions, innermost first.
            prefix = scope.qualname
            while prefix:
                container = symbols.get(prefix)
                nested = symbols.get(f"{prefix}.{head}")
                if nested is not None and container is not None and container.kind != "class":
                    return self._descend(nested, rest)
                prefix = prefix.rpartition(".")[0]
            if head in scope.local_types:
                typed = self._resolve_global(file, scope.local_types[head])
                if typed is not None and typed.kind == "class" and len(rest) == 1:
                    if (found := self._member(typed, rest[0])) is not None:
                        return found, OBSERVED
            if head in scope.local_names:  # a local shadows any module-level name
                return self._by_unique_name(file, rest)

        found = self._resolve_global(file, name)
        if found is not None:
            return found, OBSERVED
        if head in self.imports[file.path] or head in symbols:
            return None  # the import is external, or the attribute is not a definition we parsed
        return self._by_unique_name(file, rest)

    def _resolve_global(self, file: ParsedFile, name: str) -> Symbol | None:
        head, *rest = name.split(".")
        if (local := self.symbols[file.path].get(head)) is not None:
            result = self._descend(local, rest)
            return result[0] if result else None
        item = self.imports[file.path].get(head)
        if item is not None:
            return self._imported(file, item, rest)
        parts = name.split(".")
        for cut in range(len(parts) - 1, 0, -1):  # import a.b; a.b.f()
            item = self.imports[file.path].get(".".join(parts[:cut]))
            if item is not None:
                return self._imported(file, item, parts[cut:])
        for star in (i for i in file.imports if i.local == "*"):
            path = self._module_path(file, star.module)
            if path and (found := self._export(path, head)) is not None:
                result = self._descend(found, rest)
                return result[0] if result else None
        return None

    def _imported(self, file: ParsedFile, item, rest: list[str]) -> Symbol | None:
        if item.name is None:
            path = self._module_path(file, item.module)
        else:
            path = self._module_path(file, item.module)
            if path and (found := self._export(path, item.name)) is not None:
                result = self._descend(found, rest)
                return result[0] if result else None
            # `from package import module`
            separator = "" if item.module.endswith(".") else "."
            path = self._module_path(file, f"{item.module}{separator}{item.name}") if file.language == "python" else None
        if not path or not rest:
            return None
        found = self._export(path, rest[0])
        result = self._descend(found, rest[1:]) if found else None
        return result[0] if result else None

    def _export(self, path: str, name: str, depth: int = 0) -> Symbol | None:
        """Find a name in a module, following re-exports."""
        file = self.files[path]
        if name == "default":
            name = file.default_export or name
        if (found := self.symbols[path].get(name)) is not None:
            return found
        if depth >= 5:
            return None
        candidates = [i for i in file.imports if i.local in {name, "*"} and i.name is not None]
        for item in candidates:
            target = self._module_path(file, item.module)
            if target and target != path:
                wanted = name if item.local == "*" else item.name
                if (found := self._export(target, wanted, depth + 1)) is not None:
                    return found
        return None

    def _descend(self, symbol: Symbol, rest: list[str]) -> tuple[Symbol, str] | None:
        if not rest:
            return symbol, OBSERVED
        if symbol.kind == "class" and len(rest) == 1 and (found := self._member(symbol, rest[0])) is not None:
            return found, OBSERVED
        return None

    def _member(self, owner: Symbol, name: str, depth: int = 0) -> Symbol | None:
        if (found := self.symbols[owner.file].get(f"{owner.qualname}.{name}")) is not None:
            return found
        if depth < 5:
            for base in owner.bases:
                parent = self._resolve_global(self.files[owner.file], base)
                if parent is not None and parent.kind == "class" and parent is not owner:
                    if (found := self._member(parent, name, depth + 1)) is not None:
                        return found
        return None

    def _by_unique_name(self, file: ParsedFile, rest: list[str]) -> tuple[Symbol, str] | None:
        if not rest or rest[-1] in GENERIC or rest[-1].startswith("__"):
            return None
        candidates = self.methods.get((file.language, rest[-1]), [])
        return (candidates[0], INFERRED) if len(candidates) == 1 else None

    # --- modules ---------------------------------------------------------------------------------

    def _index_python_modules(self) -> dict[str, str]:
        index: dict[str, str] = {}
        packages = {posixpath.dirname(p) for p in self.files if p.endswith("__init__.py")}
        for path in self.files:
            if not path.endswith(".py"):
                continue
            stem = path[:-3].removesuffix("/__init__")
            index.setdefault(stem.replace("/", "."), path)
            root = posixpath.dirname(path)
            while root in packages:
                root = posixpath.dirname(root)
            if root:  # importable name relative to the package's parent, e.g. src/flask/app.py -> flask.app
                index.setdefault(stem[len(root) + 1 :].replace("/", "."), path)
        return index

    def _module_path(self, file: ParsedFile, module: str) -> str | None:
        if file.language == "python":
            if module.startswith("."):
                level = len(module) - len(module.lstrip("."))
                base = posixpath.dirname(file.path)
                for _ in range(level - 1):
                    base = posixpath.dirname(base)
                tail = module[level:].replace(".", "/")
                stem = "/".join(p for p in (base, tail) if p)
                return next((p for p in (f"{stem}.py", f"{stem}/__init__.py".lstrip("/")) if p in self.files), None)
            return self.python_modules.get(module)
        if module.startswith("."):
            stem = posixpath.normpath(posixpath.join(posixpath.dirname(file.path), module))
        elif module.startswith("@/"):  # the common alias for src/
            stem = "src/" + module[2:]
        else:
            return None
        bare = stem.removesuffix(".js").removesuffix(".jsx")
        options = (stem, f"{bare}.ts", f"{bare}.tsx", f"{bare}/index.ts", f"{bare}/index.tsx")
        return next((p for p in options if p in self.files), None)

    def _import_targets(self, file: ParsedFile, item) -> list[str]:
        targets = []
        path = self._module_path(file, item.module)
        if file.language == "python" and item.name not in {None, "*"}:
            separator = "" if item.module.endswith(".") else "."
            submodule = self._module_path(file, f"{item.module}{separator}{item.name}")
            if submodule:
                return [submodule]
        if path:
            targets.append(path)
        return targets
