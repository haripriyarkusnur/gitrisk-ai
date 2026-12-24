"""Where dependency graphs are kept for the explorer. Neo4j in production, a JSON snapshot otherwise."""

from __future__ import annotations

import ssl
from functools import lru_cache
from typing import Protocol

import certifi
from sqlalchemy import delete, select

from backend.app.core.config import get_settings
from backend.app.core.db import new_session
from backend.app.models import GraphSnapshot

LIMIT = 150


class GraphStore(Protocol):
    def save(self, org_id: int, repository_id: int, sha: str, graph: dict) -> None: ...
    def neighbourhood(self, org_id: int, repository_id: int, sha: str, focus: str, depth: int) -> dict: ...
    def search(self, org_id: int, repository_id: int, sha: str, text: str) -> list[dict]: ...


class SqlGraphStore:
    def save(self, org_id, repository_id, sha, graph):
        with new_session() as db:
            db.execute(delete(GraphSnapshot).where(
                GraphSnapshot.repository_id == repository_id, GraphSnapshot.commit_sha == sha))
            db.add(GraphSnapshot(org_id=org_id, repository_id=repository_id, commit_sha=sha, data=graph))
            db.commit()

    def _load(self, org_id, repository_id, sha) -> dict:
        with new_session() as db:
            data = db.scalar(select(GraphSnapshot.data).where(
                GraphSnapshot.org_id == org_id, GraphSnapshot.repository_id == repository_id,
                GraphSnapshot.commit_sha == sha))
        return data or {"nodes": [], "edges": []}

    def neighbourhood(self, org_id, repository_id, sha, focus, depth):
        graph = self._load(org_id, repository_id, sha)
        nodes = {n["id"]: n for n in graph["nodes"]}
        if focus not in nodes:
            return {"nodes": [], "edges": []}
        level = {focus: 0}
        for key, other, sign in (("target", "source", 1), ("source", "target", -1)):  # dependents, dependencies
            index: dict[str, list[str]] = {}
            for e in graph["edges"]:
                index.setdefault(e[key], []).append(e[other])
            frontier = [focus]
            for distance in range(1, depth + 1):
                following = []
                for node in frontier:
                    for neighbour in index.get(node, []):
                        if neighbour not in level and len(level) < LIMIT:
                            level[neighbour] = sign * distance
                            following.append(neighbour)
                frontier = following
        return {
            "nodes": [{**nodes[i], "level": lv} for i, lv in level.items()],
            "edges": [e for e in graph["edges"] if e["source"] in level and e["target"] in level],
        }

    def search(self, org_id, repository_id, sha, text):
        found = [n for n in self._load(org_id, repository_id, sha)["nodes"] if text.lower() in n["id"].lower()]
        return sorted(found, key=lambda n: (n["is_test"], len(n["id"])))[:30]


class Neo4jGraphStore:
    """Nodes are (:Code {key, scope, ...}) where scope is org:repository:sha, so tenants cannot meet in a path."""

    def __init__(self, uri: str, user: str, password: str):
        from neo4j import GraphDatabase

        options = {}
        if "+s://" in uri:
            # Windows can lack a public root until something else installs it, so add certifi's list to the system's.
            uri = uri.replace("+s://", "://", 1)
            options["ssl_context"] = ssl.create_default_context()
            options["ssl_context"].load_verify_locations(certifi.where())
        self._driver = GraphDatabase.driver(uri, auth=(user, password), **options)
        self._driver.execute_query("CREATE CONSTRAINT code_key IF NOT EXISTS FOR (n:Code) REQUIRE n.key IS UNIQUE")
        self._driver.execute_query("CREATE INDEX code_scope IF NOT EXISTS FOR (n:Code) ON (n.scope)")

    @staticmethod
    def _scope(org_id, repository_id, sha) -> str:
        return f"{org_id}:{repository_id}:{sha}"

    def save(self, org_id, repository_id, sha, graph):
        scope = self._scope(org_id, repository_id, sha)
        nodes = [{**n, "key": f"{scope}|{n['id']}", "scope": scope} for n in graph["nodes"]]
        edges = [{**e, "from": f"{scope}|{e['source']}", "to": f"{scope}|{e['target']}"} for e in graph["edges"]]

        def write(tx):
            tx.run("MATCH (n:Code {scope: $scope}) DETACH DELETE n", scope=scope)
            for i in range(0, len(nodes), 2000):
                tx.run("UNWIND $rows AS row CREATE (n:Code) SET n = row", rows=nodes[i : i + 2000])
            for i in range(0, len(edges), 2000):
                tx.run(
                    "UNWIND $rows AS row MATCH (a:Code {key: row.from}), (b:Code {key: row.to}) "
                    "CREATE (a)-[:DEPENDS_ON {kind: row.kind, provenance: row.provenance, line: row.line}]->(b)",
                    rows=edges[i : i + 2000],
                )

        with self._driver.session() as session:
            session.execute_write(write)

    def neighbourhood(self, org_id, repository_id, sha, focus, depth):
        scope, depth = self._scope(org_id, repository_id, sha), max(1, min(int(depth), 5))
        level: dict[str, dict] = {}
        with self._driver.session() as session:
            start = session.run("MATCH (n:Code {key: $key}) RETURN properties(n) AS n", key=f"{scope}|{focus}").single()
            if start is None:
                return {"nodes": [], "edges": []}
            level[start["n"]["key"]] = {**start["n"], "level": 0}
            for pattern, sign in (("<-[:DEPENDS_ON*1..%d]-", 1), ("-[:DEPENDS_ON*1..%d]->", -1)):
                rows = session.run(
                    f"MATCH p = (f:Code {{key: $key}}){pattern % depth}(n:Code) WHERE n <> f "
                    "RETURN properties(n) AS n, min(length(p)) AS d ORDER BY d LIMIT $limit",
                    key=f"{scope}|{focus}", limit=LIMIT,
                )
                for row in rows:
                    if len(level) < LIMIT:
                        level.setdefault(row["n"]["key"], {**row["n"], "level": sign * row["d"]})
            edges = session.run(
                "MATCH (a:Code)-[r:DEPENDS_ON]->(b:Code) WHERE a.key IN $keys AND b.key IN $keys "
                "RETURN a.id AS source, b.id AS target, r.kind AS kind, r.provenance AS provenance, r.line AS line",
                keys=list(level),
            ).data()
        return {"nodes": [_public(n) for n in level.values()], "edges": edges}

    def search(self, org_id, repository_id, sha, text):
        records, _, _ = self._driver.execute_query(
            "MATCH (n:Code {scope: $scope}) WHERE toLower(n.id) CONTAINS toLower($text) "
            "RETURN properties(n) AS n ORDER BY n.is_test, size(n.id) LIMIT 30",
            scope=self._scope(org_id, repository_id, sha), text=text,
        )
        return [_public(r["n"]) for r in records]


def _public(node: dict) -> dict:
    fields = {"id", "kind", "name", "file", "line", "component", "is_test", "removed", "level"}
    return {"file": None, "line": None, "component": None, **{k: v for k, v in node.items() if k in fields}}


@lru_cache
def graph_store() -> GraphStore:
    s = get_settings()
    return Neo4jGraphStore(s.neo4j_uri, s.neo4j_user, s.neo4j_password) if s.graph_backend == "neo4j" else SqlGraphStore()
