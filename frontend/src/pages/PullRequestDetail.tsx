import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Bars } from "../components/charts";
import { Empty, Loading, Notice, Page, Panel, Result, Risk, Sha, Tag, isActive, when } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { api, query, type Analysis, type Comparison, type Diff, type PullRequestDetail as Detail } from "../services/api";

export default function PullRequestDetail() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const client = useQueryClient();
  const { data: pr, error } = useApi<Detail>(`/pull-requests/${id}`, (d) => (isActive(d?.analysis?.status) ? 2000 : 20000));
  const requested = Number(params.get("analysis"));
  const shown = pr?.history.find((h) => h.id === requested) ?? pr?.analysis ?? null;
  const analysis = useApi<Analysis>(shown && shown.status === "completed" ? `/analyses/${shown.id}` : null);
  const rerun = useMutation({
    mutationFn: () => api(`/pull-requests/${id}/analyses`, "POST"),
    onSuccess: () => { setParams({}); return client.invalidateQueries({ queryKey: [`/pull-requests/${id}`] }); },
  });
  if (!pr) return <Page title="Pull request"><Loading error={error} /></Page>;
  const position = pr.history.findIndex((h) => h.id === shown?.id);
  const earlier = pr.history.slice(position + 1).find((h) => h.status === "completed");
  return (
    <Page
      title={<>#{pr.number} {pr.title}</>}
      aside={<div className="flex gap-2">
        {pr.url && <a className="button" href={pr.url} target="_blank" rel="noreferrer">Open on GitHub</a>}
        <button className="button" disabled={rerun.isPending || isActive(pr.analysis?.status)} onClick={() => rerun.mutate()}>Analyze again</button>
      </div>}
    >
      <p className="-mt-4 text-muted">
        {pr.repository.full_name}, {pr.author} wants to merge {pr.branch} into {pr.base_branch} {pr.repository.is_demo && <Tag>Simulated</Tag>}
      </p>
      {rerun.error && <Notice tone="error">{rerun.error.message}</Notice>}
      {shown && !shown.is_current && (
        <Notice>This result is outdated. It covers commit <Sha value={shown.head_sha} />, and the pull request is now at <Sha value={pr.head_sha} />. <Link to={`/pull-requests/${pr.id}`}>Show the latest</Link></Notice>
      )}
      {!shown && <Notice>This pull request has not been analyzed yet.</Notice>}
      {shown && isActive(shown.status) && <Notice>{shown.status === "retrying" ? `Attempt ${shown.attempts} failed (${shown.error}). It will run again shortly.` : "The analysis is in progress. This page updates by itself."}</Notice>}
      {shown?.status === "failed" && <Notice tone="error">The analysis failed after {shown.attempts} attempt(s): {shown.error}. No risk was assessed.</Notice>}
      {analysis.error && <Loading error={analysis.error} />}
      {analysis.data?.report && <Report analysis={analysis.data} repositoryId={pr.repository.id} />}
      {earlier && shown?.status === "completed" && <Compare previous={earlier.id} latest={shown.id} />}
      <Panel title="Analysis history" flush>
        <table className="table">
          <thead><tr><th>Commit</th><th>Result</th><th>Requested by</th><th>Started</th><th>Duration</th></tr></thead>
          <tbody>
            {pr.history.map((h) => (
              <tr key={h.id} className={h.id === shown?.id ? "bg-page" : ""}>
                <td><Link to={`?analysis=${h.id}`}><Sha value={h.head_sha} /></Link>{h.run > 0 && ` run ${h.run + 1}`} {!h.is_current && <Tag>Outdated</Tag>}</td>
                <td><Result analysis={h} /></td>
                <td>{h.triggered_by}</td>
                <td className="whitespace-nowrap">{when(h.created_at)}</td>
                <td>{h.duration_seconds === null ? "" : `${h.duration_seconds} s`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </Page>
  );
}

function Report({ analysis, repositoryId }: { analysis: Analysis; repositoryId: number }) {
  const report = analysis.report!, risk = analysis.risk!, changes = analysis.changes!, impact = analysis.impact!;
  const evidence = new Map(report.evidence.map((e) => [e.id, e]));
  const graph = (node: string) => `/dependencies${query({ repository: repositoryId, sha: analysis.head_sha, focus: node })}`;
  return (
    <>
      <div className="grid gap-5 lg:grid-cols-[1fr_20rem]">
        <Panel>
          <div className="mb-3 flex flex-wrap items-baseline gap-x-3"><Risk level={report.risk_level} large /><span className="text-muted">Commit <Sha value={analysis.head_sha} /></span></div>
          <p className="max-w-prose text-base">{report.summary}</p>
          <ul className="mt-4 space-y-3">
            {report.findings.map((f) => (
              <li key={f.statement}>
                {f.statement}
                <details className="text-muted">
                  <summary className="cursor-pointer">Evidence ({f.evidence.length})</summary>
                  <ul className="mt-1 list-disc space-y-1 pl-5">{f.evidence.map((id) => <li key={id} className="break-words">{evidence.get(id)?.text} <Tag>{evidence.get(id)?.provenance}</Tag></li>)}</ul>
                </details>
              </li>
            ))}
          </ul>
        </Panel>
        <Panel title={risk.kind === "model" ? `Probability ${(risk.score * 100).toFixed(0)}%` : `Score ${risk.score.toFixed(2)}`}
          note={risk.kind === "model" ? risk.version : "From fixed rules. This is not a probability."}>
          {risk.factors.length ? <Bars rows={risk.factors.map((f) => ({ label: f.label, value: f.contribution, detail: String(f.value) }))} /> : <p className="text-muted">No risk factor applies.</p>}
          {risk.kind === "heuristic" && risk.model && (
            <details className="mt-4 border-t border-line pt-3">
              <summary className="cursor-pointer">Model estimate: {(risk.model.probability * 100).toFixed(1)}%{risk.model.is_synthetic && " (trained on simulated data)"}</summary>
              {risk.model.is_synthetic && <p className="my-2 text-muted">No real deployment outcome informed this estimate. Do not use it for release decisions.</p>}
              <Bars signed rows={risk.model.factors.map((f) => ({ label: f.label, value: f.contribution }))} />
            </details>
          )}
        </Panel>
      </div>

      <Panel title="What changed" flush>
        {changes.symbols.length + changes.module_changes.length === 0 ? <Empty>No analyzed code definition changed.</Empty> : (
          <table className="table">
            <thead><tr><th>Code</th><th>Change</th><th>Details</th></tr></thead>
            <tbody>
              {changes.symbols.map((s) => (
                <tr key={s.id}>
                  <td><Link to={graph(s.id)}><code>{s.name}</code></Link><div className="text-muted break-all">{s.file}:{s.start}-{s.end}</div></td>
                  <td className="capitalize">{s.change}</td>
                  <td>
                    {[...s.params_added.map((p) => `Parameter ${p} added`), ...s.params_removed.map((p) => `Parameter ${p} removed`), ...s.call_changes].map((d) => <div key={d} className="break-words">{d}</div>)}
                    {s.complexity_before !== null && s.complexity_before !== s.complexity && <div>Complexity {s.complexity_before} to {s.complexity}</div>}
                  </td>
                </tr>
              ))}
              {changes.module_changes.map((m) => (
                <tr key={m.file}><td><Link to={graph(m.file)}><code>{m.file}</code></Link></td><td>Modified</td><td>Module-level code, line {m.lines.map(([a, b]) => (a === b ? a : `${a}-${b}`)).join(", ")}</td></tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      <Panel title="What depends on it" note="Observed links come from imports and scope. Inferred links only match a method name, so confirm them." flush>
        {impact.impacted.length === 0 ? <Empty>No dependent code was found.</Empty> : (
          <div className="max-h-96 overflow-y-auto">
            <table className="table">
              <thead><tr><th>Affected</th><th>Path from the change</th><th>Link</th></tr></thead>
              <tbody>
                {impact.impacted.map((i) => (
                  <tr key={i.id}>
                    <td><Link to={graph(i.id)}><code>{i.name}</code></Link><div className="text-muted">{i.kind}</div></td>
                    <td><code>{i.path.map((p) => p.id.split("::").pop()!.replace("endpoint:", "")).join(" ← ")}</code></td>
                    <td><Tag>{i.provenance}</Tag></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title="Recommended tests">
          {report.recommended_tests.length === 0 ? <p className="text-muted">No specific test is needed for this change.</p> : (
            <ul className="space-y-3">{report.recommended_tests.map((t) => <li key={t.title}><span className="font-medium break-words">{t.title}</span><div className="text-muted">{t.reason}</div></li>)}</ul>
          )}
        </Panel>
        <Panel title="Similar past incidents">
          {report.historical_incidents.length === 0 ? <p className="text-muted">No similar incident is recorded.</p> : (
            <ul className="space-y-4">
              {report.historical_incidents.map((i) => (
                <li key={i.incident_id}>
                  <div className="font-medium">{i.source_url ? <a href={i.source_url} target="_blank" rel="noreferrer">{i.incident_id}</a> : i.incident_id}: {i.title}</div>
                  <div className="my-1 flex gap-2"><Tag>{i.comparability} match</Tag>{i.is_synthetic && <Tag>Simulated</Tag>}</div>
                  <p>{i.relevance}</p>
                  {i.root_cause && <p className="text-muted">Cause: {i.root_cause}</p>}
                  {i.resolution && <p className="text-muted">Fix: {i.resolution}</p>}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
      <Panel title="What this report cannot tell you">
        <ul className="max-w-prose list-disc space-y-1 pl-5">{[...report.missing_evidence, ...report.limitations].map((l) => <li key={l} className="break-words">{l}</li>)}</ul>
        <p className="mt-3 text-muted">{report.written_by === "template" ? "Text generated from a fixed template." : `Text written by ${report.written_by} and checked against the evidence.`}</p>
      </Panel>
    </>
  );
}

function Compare({ previous, latest }: { previous: number; latest: number }) {
  const { data } = useApi<Comparison>(`/analyses/compare${query({ previous, latest })}`);
  if (!data) return null;
  const rows: [string, Diff][] = [["Affected components", data.components], ["Changed code", data.symbols], ["Recommended tests", data.tests]];
  const changed = rows.filter(([, d]) => d.added.length + d.removed.length > 0);
  return (
    <Panel title="Compared with the previous analysis">
      <p>
        <Sha value={data.previous.head_sha} /> to <Sha value={data.latest.head_sha} />.{" "}
        {data.score_change === null ? "The scores come from different scorers and cannot be compared."
          : data.score_change === 0 ? "The score did not change." : `The score ${data.score_change > 0 ? "rose" : "fell"} by ${Math.abs(data.score_change).toFixed(2)}.`}
        {changed.length === 0 && " The findings are the same."}
      </p>
      {changed.map(([label, diff]) => (
        <div key={label} className="mt-3">
          <h3 className="font-medium">{label}</h3>
          <ul>{diff.added.map((x) => <li key={x} className="break-all">+ {x}</li>)}{diff.removed.map((x) => <li key={x} className="break-all text-muted">− {x}</li>)}</ul>
        </div>
      ))}
    </Panel>
  );
}
