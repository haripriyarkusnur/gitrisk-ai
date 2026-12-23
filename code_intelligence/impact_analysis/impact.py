"""Find what depends on the changed code, with the path that proves it."""

from __future__ import annotations

import copy
from collections import deque
from dataclasses import dataclass, field

from code_intelligence.changes import ChangeSet
from code_intelligence.dependency_graph import Graph, build_graph
from code_intelligence.dependency_graph.builder import INFERRED, OBSERVED
from code_intelligence.model import ParsedFile

MAX_DEPTH = 5


@dataclass
class ImpactResult:
    graph: Graph
    changed: list[str]
    impacted: list[dict] = field(default_factory=list)  # nodes with distance, provenance and path
    components: list[dict] = field(default_factory=list)
    tests: list[dict] = field(default_factory=list)  # existing tests that reach the change
    untested: list[str] = field(default_factory=list)  # changed code no test was found to reach
    broken_callers: list[dict] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "changed": self.changed,
            "impacted": self.impacted,
            "components": self.components,
            "tests": self.tests,
            "untested": self.untested,
            "broken_callers": self.broken_callers,
        }


def analyze_impact(snapshot: dict[str, ParsedFile], changes: ChangeSet) -> ImpactResult:
    """`snapshot` holds every parsed file at the head commit."""
    graph = build_graph(_with_removed_symbols(snapshot, changes).values())
    dependents = graph.dependents()

    starts = [s.id for s in changes.symbols if s.change != "added" and s.id in graph.nodes and not s.is_test]
    starts += [m["file"] for m in changes.module_changes if m["file"] in graph.nodes]
    result = ImpactResult(graph, sorted({s.id for s in changes.symbols} | set(starts)))

    # Observed edges are explored first so a node is only "inferred" when no observed path exists.
    best: dict[str, dict] = {}
    for allowed in ({OBSERVED}, {OBSERVED, INFERRED}):
        for start in starts:
            for hit in _reach(start, dependents, allowed):
                node_id = hit["path"][-1]["id"]
                known = best.get(node_id)
                if node_id in starts or (known and known["provenance"] == OBSERVED and hit["provenance"] == INFERRED):
                    continue
                if known is None or (hit["provenance"], hit["distance"]) == (known["provenance"], known["distance"]):
                    if known is None:
                        best[node_id] = hit
                elif hit["distance"] < known["distance"]:
                    best[node_id] = hit

    reached: set[str] = set()
    for node_id, hit in sorted(best.items(), key=lambda kv: (kv[1]["distance"], kv[0])):
        node = graph.nodes[node_id]
        entry = {
            "id": node_id, "name": node.name, "kind": node.kind, "file": node.file, "component": node.component, **hit,
        }
        if node.is_test:
            result.tests.append(entry)
            reached.add(hit["path"][0]["id"])
        else:
            result.impacted.append(entry)

    # `best` keeps one path per test, so ask per changed symbol whether any test reaches it.
    for symbol in changes.symbols:
        if symbol.is_test or symbol.change in {"removed", "moved"} or symbol.kind == "class":
            continue
        # A test that constructs the class probably exercises its methods, which are often called dynamically.
        owner = symbol.id.rpartition(".")[0] if symbol.kind == "method" else None
        starts_here = [i for i in (symbol.id, owner) if i in graph.nodes]
        hits = [h for i in starts_here for h in _reach(i, dependents, {OBSERVED, INFERRED})]
        if symbol.id not in reached and not any(graph.nodes[h["path"][-1]["id"]].is_test for h in hits):
            target = owner if owner in graph.nodes else symbol.id  # one entry per class
            if target not in result.untested:
                result.untested.append(target)

    changed_components = {graph.nodes[i].component for i in result.changed if i in graph.nodes}
    components: dict[str, dict] = {}
    for entry in result.impacted:
        name = entry["component"]
        if name is None or name in changed_components:
            continue
        item = components.setdefault(
            name, {"name": name, "distance": entry["distance"], "provenance": entry["provenance"], "via": entry["path"]}
        )
        if item["provenance"] == INFERRED and entry["provenance"] == OBSERVED:
            item.update(distance=entry["distance"], provenance=OBSERVED, via=entry["path"])
    result.components = sorted(components.values(), key=lambda c: (c["distance"], c["name"]))

    for symbol in changes.symbols:
        if symbol.change == "removed":
            for edge in dependents.get(symbol.id, []):
                source = graph.nodes[edge.source]
                if edge.kind != "imports" and not source.removed:
                    result.broken_callers.append(
                        {"removed": symbol.id, "caller": edge.source, "file": source.file, "line": edge.line}
                    )

    total = graph.resolved_calls + graph.unresolved_calls
    if total:
        result.limitations.append(
            f"{graph.unresolved_calls} of {total} calls in the repository target libraries, built-ins or dynamic code "
            "and are not in the graph. Dependencies through reflection, configuration or other repositories are not visible."
        )
    return result


def _reach(start: str, dependents: dict, allowed: set[str]) -> list[dict]:
    hits, seen = [], {start}
    queue = deque([(start, OBSERVED, [{"id": start}])])
    while queue:
        node, provenance, path = queue.popleft()
        if len(path) > MAX_DEPTH:
            continue
        for edge in dependents.get(node, []):
            # Importing a module matters only when module-level code itself changed, one step away.
            if edge.source in seen or edge.provenance not in allowed or (edge.kind == "imports" and len(path) > 1):
                continue
            seen.add(edge.source)
            combined = INFERRED if INFERRED in (provenance, edge.provenance) else OBSERVED
            step = {"id": edge.source, "relation": edge.kind, "provenance": edge.provenance, "line": edge.line}
            hits.append({"distance": len(path), "provenance": combined, "path": [*path, step]})
            queue.append((edge.source, combined, [*path, step]))
    return hits


def _with_removed_symbols(snapshot: dict[str, ParsedFile], changes: ChangeSet) -> dict[str, ParsedFile]:
    """Keep definitions deleted by the change so callers left behind still resolve to them."""
    files = dict(snapshot)
    for path, base in changes.base_files.items():
        head = files.get(path)
        kept = {s.qualname for s in head.symbols} if head else set()
        gone = [copy.copy(s) for s in base.symbols if s.qualname not in kept]
        for symbol in gone:
            symbol.removed = True
        if head is None:
            files[path] = ParsedFile(path=path, language=base.language, symbols=gone)
        elif gone:
            merged = copy.copy(head)
            merged.symbols = [*head.symbols, *gone]
            files[path] = merged
    return files
