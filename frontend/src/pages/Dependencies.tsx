import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { GetStarted } from "../components/GetStarted";
import { Graph3D } from "../components/Graph3D";
import { GraphView } from "../components/GraphView";
import { Empty, Loading, Page, Panel, Sha } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { query, type GraphData, type Repository, type Settings } from "../services/api";

export default function Dependencies() {
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const [flat, setFlat] = useState(false);
  const [fly, setFly] = useState(() => localStorage.getItem("select") !== "graph");
  const stored = useApi<Settings>("/settings").data?.graph_backend === "neo4j";
  const repositories = useApi<Repository[]>("/repositories");
  const repository = params.get("repository") ?? repositories.data?.[0]?.id?.toString();
  const focus = params.get("focus"), sha = params.get("sha"), depth = params.get("depth") ?? "2";
  const base = repository ? `/repositories/${repository}/graph` : null;
  const graph = useApi<GraphData>(base && focus ? base + query({ focus, sha, depth }) : null);
  const matches = useApi<GraphData>(base && (search || !focus) ? base + query({ search, sha }) : null);
  const go = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(location.search); // `params` can lag behind quick changes
    for (const [k, v] of Object.entries(changes)) if (v) next.set(k, v); else next.delete(k);
    setParams(next);
  };
  const commit = graph.data?.commit_sha ?? matches.data?.commit_sha;
  const view = graph.data && focus && <div className="overflow-x-auto p-3"><GraphView data={graph.data} focus={focus} onSelect={(id) => go({ focus: id })} /></div>;
  if (repositories.data?.length === 0)
    return <Page title="Dependency explorer"><GetStarted purpose="Turn your code into a 3D map and follow what each function uses and what depends on it." /></Page>;
  return (
    <Page title="Dependency explorer" aside={commit && <span className="text-muted">Commit <Sha value={commit} />{stored && ", read from Neo4j"}</span>}>
      <div className="flex flex-wrap gap-2">
        <select className="field" aria-label="Repository" value={repository ?? ""} onChange={(e) => go({ repository: e.target.value, focus: null, sha: null })}>
          {repositories.data?.map((r) => <option key={r.id} value={r.id}>{r.full_name}</option>)}
        </select>
        <input className="field w-full sm:w-72" type="search" aria-label="Find code" placeholder="Find a function, class or file" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select className="field" aria-label="Distance" value={depth} onChange={(e) => go({ depth: e.target.value })}>
          {[1, 2, 3, 4].map((d) => <option key={d} value={d}>{d} step{d > 1 ? "s" : ""}</option>)}
        </select>
      </div>
      {(search || !focus) && (
        <Panel title="Matching code" flush>
          {!matches.data ? <div className="px-5 pb-5"><Loading error={matches.error ?? repositories.error} /></div> : matches.data.nodes.length === 0 ? <Empty>{matches.data.commit_sha ? "Nothing matches." : "No commit of this repository has been analyzed yet."}</Empty> : (
            <ul className="max-h-72 overflow-y-auto px-5 pb-4">
              {matches.data.nodes.map((n) => <li key={n.id}><button className="cursor-pointer py-1 text-left text-accent hover:underline" onClick={() => { go({ focus: n.id }); setSearch(""); }}><code>{n.id}</code></button> <span className="text-muted">{n.kind}</span></li>)}
            </ul>
          )}
        </Panel>
      )}
      {focus && (
        <Panel title={<code>{focus}</code>} note={flat ? "Arrows point from code to what it uses. Dashed lines are inferred from a method name. Select a box to move there."
          : "What it uses is on the left, and what depends on it is on the right. Dashed lines are inferred from a method name. Drag to turn, or select a name."} flush>
          <div className="flex flex-wrap items-center gap-x-8 gap-y-3 px-5 pb-4">
          <div className="flex gap-1" role="group" aria-label="View">
            {[["3D", false], ["Flat", true]].map(([label, value]) => <button key={String(label)} className={`button ${flat === value ? "primary" : ""}`} aria-pressed={flat === value} onClick={() => setFlat(value as boolean)}>{label}</button>)}
          </div>
          {!flat && (
            <div className="flex flex-wrap items-center gap-1" role="group" aria-label="When I select code">
              <span className="mr-2 text-muted">When I select code</span>
              {[["Fly to it", true], ["Show its graph", false]].map(([label, value]) => (
                <button key={String(label)} className={`button ${fly === value ? "primary" : ""}`} aria-pressed={fly === value}
                  onClick={() => { setFly(value as boolean); localStorage.setItem("select", value ? "fly" : "graph"); }}>{label}</button>
              ))}
              <span className="ml-2 text-muted">{fly ? "The camera moves to it and the graph stays the same." : "A new graph is drawn with it in the middle."}</span>
            </div>
          )}
          </div>
          {!graph.data ? <div className="px-5 pb-5"><Loading error={graph.error} /></div> : graph.data.nodes.length === 0 ? <Empty>This code is not in the graph for this commit.</Empty> : flat ? view : (
            <>
              <Graph3D className="hero !rounded-none !border-x-0 h-[26rem] sm:h-[34rem]" name="Dependency graph" layout="layers" fly={fly} onSelect={(id) => go({ focus: id })} fallback={view}
                nodes={graph.data.nodes.map((n) => ({ id: n.id, label: n.name, kind: n.kind, level: n.level ?? 0, main: n.id === focus }))}
                edges={graph.data.edges.map((e) => ({ source: e.source, target: e.target, inferred: e.provenance === "inferred" }))} />
              <ul className="flex flex-wrap gap-x-5 gap-y-1 px-5 py-3 text-muted">{["Sphere: function", "Cube: class", "Diamond: endpoint", "Cylinder: table", "Ring: file"].map((x) => <li key={x}>{x}</li>)}</ul>
            </>
          )}
        </Panel>
      )}
    </Page>
  );
}
