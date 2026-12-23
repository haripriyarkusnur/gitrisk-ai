import { Link, useSearchParams } from "react-router-dom";
import { Empty, Loading, Page, Panel, Result, Sha, Tag, isActive, when } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { query, type PullRequest, type Repository } from "../services/api";

export default function PullRequests() {
  const [params, setParams] = useSearchParams();
  const page = Number(params.get("page") ?? 1);
  const set = (key: string, value: string) => setParams((old) => {
    const next = new URLSearchParams(old);
    if (key !== "page") next.delete("page");
    if (value) next.set(key, value); else next.delete(key);
    return next;
  }, { replace: true });
  const repositories = useApi<Repository[]>("/repositories");
  const { data, error } = useApi<{ total: number; size: number; items: PullRequest[] }>(
    `/pull-requests${query({ q: params.get("q"), risk: params.get("risk"), repository_id: params.get("repository"), page })}`,
    (d) => (d?.items.some((p) => isActive(p.analysis?.status)) ? 3000 : 20000),
  );
  return (
    <Page title="Pull requests">
      <div className="flex flex-wrap gap-2">
        <input className="field w-64" type="search" aria-label="Search" placeholder="Number or title" value={params.get("q") ?? ""} onChange={(e) => set("q", e.target.value)} />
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
          {data.items.length === 0 ? <Empty>No pull request matches. New ones appear here when GitHub sends them.</Empty> : (
            <table className="table">
              <thead><tr><th>Pull request</th><th>Risk</th><th>Repository</th><th>Commit</th><th>Updated</th></tr></thead>
              <tbody>
                {data.items.map((p) => (
                  <tr key={p.id}>
                    <td><Link to={`/pull-requests/${p.id}`}>#{p.number} {p.title}</Link><div className="text-muted">{p.author}, {p.branch}</div></td>
                    <td><Result analysis={p.analysis} /></td>
                    <td className="whitespace-nowrap">{p.repository.full_name} {p.repository.is_demo && <Tag>Simulated</Tag>}</td>
                    <td><Sha value={p.head_sha} /></td>
                    <td className="whitespace-nowrap">{when(p.updated_at)}</td>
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
