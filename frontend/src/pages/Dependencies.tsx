import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { GraphView } from "../components/GraphView";
import { Empty, Loading, Page, Panel, Sha } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { query, type GraphData, type Repository } from "../services/api";

export default function Dependencies() {
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const repositories = useApi<Repository[]>("/repositories");
  const repository = params.get("repository") ?? repositories.data?.[0]?.id?.toString();
  const focus = params.get("focus"), sha = params.get("sha"), depth = params.get("depth") ?? "2";
  const base = repository ? `/repositories/${repository}/graph` : null;
  const graph = useApi<GraphData>(base && focus ? base + query({ focus, sha, depth }) : null);
  const matches = useApi<GraphData>(base && (search || !focus) ? base + query({ search, sha }) : null);
  const go = (changes: Record<string, string | null>) => setParams((old) => {
    const next = new URLSearchParams(old);
    for (const [k, v] of Object.entries(changes)) if (v) next.set(k, v); else next.delete(k);
    return next;
  });
  const commit = graph.data?.commit_sha ?? matches.data?.commit_sha;
  return (
    <Page title="Dependency explorer" aside={commit && <span className="text-muted">Commit <Sha value={commit} /></span>}>
      <div className="flex flex-wrap gap-2">
        <select className="field" aria-label="Repository" value={repository ?? ""} onChange={(e) => go({ repository: e.target.value, focus: null, sha: null })}>
          {repositories.data?.map((r) => <option key={r.id} value={r.id}>{r.full_name}</option>)}
        </select>
        <input className="field w-72" type="search" aria-label="Find code" placeholder="Find a function, class or file" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select className="field" aria-label="Distance" value={depth} onChange={(e) => go({ depth: e.target.value })}>
          {[1, 2, 3, 4].map((d) => <option key={d} value={d}>{d} step{d > 1 ? "s" : ""}</option>)}
        </select>
      </div>
      {(search || !focus) && (
        <Panel title="Matching code" flush>
          {!matches.data ? <div className="px-4 pb-4"><Loading error={matches.error ?? repositories.error} /></div> : matches.data.nodes.length === 0 ? <Empty>{matches.data.commit_sha ? "Nothing matches." : "No commit of this repository has been analyzed yet."}</Empty> : (
            <ul className="max-h-72 overflow-y-auto px-4 pb-3">
              {matches.data.nodes.map((n) => <li key={n.id}><button className="cursor-pointer py-1 text-left text-accent hover:underline" onClick={() => { go({ focus: n.id }); setSearch(""); }}><code>{n.id}</code></button> <span className="text-muted">{n.kind}</span></li>)}
            </ul>
          )}
        </Panel>
      )}
      {focus && (
        <Panel title={<code>{focus}</code>} note="Arrows point from code to what it uses. Dashed lines are inferred from a method name. Select a box to move there." flush>
          {!graph.data ? <div className="px-4 pb-4"><Loading error={graph.error} /></div> : graph.data.nodes.length === 0 ? <Empty>This code is not in the graph for this commit.</Empty> : <div className="p-3"><GraphView data={graph.data} focus={focus} onSelect={(id) => go({ focus: id })} /></div>}
        </Panel>
      )}
    </Page>
  );
}
