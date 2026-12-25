import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AddPullRequest } from "../components/AddPullRequest";
import { GetStarted } from "../components/GetStarted";
import { Empty, Loading, Page, Panel, Result, Sha, Tag, isActive, when } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { query, titleOf, type PullRequest, type Repository } from "../services/api";

export default function PullRequests() {
  const [params, setParams] = useSearchParams();
  const page = Number(params.get("page") ?? 1);
  const [search, setSearch] = useState(params.get("q") ?? "");
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(location.search); // `params` can lag behind when two filters change quickly
    if (key !== "page") next.delete("page");
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
  };
  const repositories = useApi<Repository[]>("/repositories");
  const { data, error } = useApi<{ total: number; size: number; items: PullRequest[] }>(
    `/pull-requests${query({ q: params.get("q"), risk: params.get("risk"), repository_id: params.get("repository"), page })}`,
    (d) => (d?.items.some((p) => isActive(p.analysis?.status)) ? 3000 : 20000), true,
  );
  const filtered = ["q", "risk", "repository", "page"].some((key) => params.get(key));
  if (!data && !filtered && !search) return <Page title="Analyze"><Loading error={error} /></Page>; // the box moves once we know if there are reports
  if (data?.total === 0 && !filtered && !search)
    return <Page title="Analyze"><GetStarted purpose="Every code change you analyze is listed here with its risk." /></Page>;
  return (
    <Page title="Analyze">
      <Panel title="Paste a GitHub link" note="Paste a pull request link to check that change, or a project link to check its newest code change. For a private project, we show you what to do."><AddPullRequest /></Panel>
      <div className="flex flex-wrap gap-2">
        <input className="field w-full sm:w-64" type="search" aria-label="Search" placeholder="Number or title" value={search} onChange={(e) => { setSearch(e.target.value); set("q", e.target.value); }} />
        <select className="field" aria-label="Risk" value={params.get("risk") ?? ""} onChange={(e) => set("risk", e.target.value)}>
          <option value="">Any risk</option><option value="HIGH">High</option><option value="MEDIUM">Medium</option><option value="LOW">Low</option>
        </select>
        <select className="field" aria-label="Repository" value={params.get("repository") ?? ""} onChange={(e) => set("repository", e.target.value)}>
          <option value="">All repositories</option>
          {repositories.data?.map((r) => <option key={r.id} value={r.id}>{r.full_name}</option>)}
        </select>
      </div>
      {!data ? <Loading error={error} /> : (
        <Panel flush>
          {data.items.length === 0 ? <Empty>No report matches.</Empty> : (
            <table className="table stack">
              <thead><tr><th>Change</th><th>Risk</th><th>Repository</th><th>Commit</th><th>Updated</th></tr></thead>
              <tbody>
                {data.items.map((p) => (
                  <tr key={p.id}>
                    <td><Link className="font-medium" to={`/pull-requests/${p.id}`}>{titleOf(p)}</Link><div className="mt-0.5 text-muted">{p.author}, {p.branch}</div></td>
                    <td data-label="Risk"><Result analysis={p.analysis} /></td>
                    <td data-label="Repository" className="whitespace-nowrap"><span>{p.repository.full_name} {p.repository.is_demo && <Tag>Simulated</Tag>}</span></td>
                    <td data-label="Commit"><Sha value={p.head_sha} /></td>
                    <td data-label="Updated" className="whitespace-nowrap">{when(p.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      )}
      {data && data.total > data.size && (
        <nav className="flex items-center gap-3" aria-label="Pages">
          <button className="button" disabled={page <= 1} onClick={() => set("page", String(page - 1))}>Previous</button>
          <span className="text-muted">Page {page} of {Math.ceil(data.total / data.size)}</span>
          <button className="button" disabled={page * data.size >= data.total} onClick={() => set("page", String(page + 1))}>Next</button>
        </nav>
      )}
    </Page>
  );
}
