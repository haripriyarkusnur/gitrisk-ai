import { useQueries } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { TrendChart } from "../components/charts";
import { CountUp } from "../components/CountUp";
import { GetStarted } from "../components/GetStarted";
import { Graph3D, levelColor, useReach } from "../components/Graph3D";
import { Reach } from "../components/Reach";
import { Tilt } from "../components/Tilt";
import { Empty, Hero, Loading, Page, Panel, Risk } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { api, query, titleOf, type Analysis, type Level, type Overview as Data, type PullRequest } from "../services/api";

const LEVELS: Level[] = ["HIGH", "MEDIUM", "LOW"];

export default function Overview() {
  const { data, error } = useApi<Data>("/overview", () => 15000);
  if (!data) return <Page title="Overview"><Loading error={error} /></Page>;
  const waiting = (data.statuses.queued ?? 0) + (data.statuses.running ?? 0) + (data.statuses.retrying ?? 0);
  if (data.analyzed + waiting + (data.statuses.failed ?? 0) === 0 && data.high_risk.length === 0)
    return <Page title="Overview"><GetStarted purpose="GitRisk AI reads a code change, finds the code that depends on it, and tells you how risky it is to release." /></Page>;
  return (
    <Page title="Overview" aside={<span className="text-muted">Last {data.days} days</span>}>
      <Hero className="relative grid overflow-hidden !p-0 lg:grid-cols-[19rem_minmax(0,1fr)]">
        <div className="relative z-10 flex flex-col justify-center p-6 sm:p-8">
          <p className="text-7xl font-semibold tracking-tight sm:text-8xl"><CountUp value={data.analyzed} /></p>
          <h2 className="mt-1 text-lg font-medium">Changes analyzed</h2>
          <p className="mt-3 text-deep-muted">{waiting} in progress, {data.statuses.failed ?? 0} failed</p>
        </div>
        {data.high_risk.length > 0 ? <TopRisk open={data.high_risk} /> : <p className="flex min-h-40 items-center p-6 text-deep-muted">No change is rated high risk.</p>}
      </Hero>
      <ul className="grid grid-cols-3 gap-3 sm:gap-4">
        {LEVELS.map((level) => (
          <li key={level}>
            <Tilt>
              <Link to={`/pull-requests?risk=${level}`} className="card flex flex-col-reverse items-start justify-between gap-3 p-3.5 sm:flex-row sm:items-center sm:p-5 !text-ink hover:no-underline" style={{ borderBottom: `3px solid ${levelColor(level)}` }}>
                <Risk level={level} />
                <span className="lifted text-5xl leading-none font-semibold tabular-nums"><CountUp value={data.levels[level]} /></span>
              </Link>
            </Tilt>
          </li>
        ))}
      </ul>
      <div className="grid gap-5 xl:grid-cols-2">
        <Panel title="Risk by day"><TrendChart trend={data.trend} /></Panel>
        <Panel title="Highest risk now" flush>
          {data.high_risk.length === 0 ? <Empty>No open result is rated high risk.</Empty> : (
            <ul className="divide-y divide-line border-t border-line">
              {data.high_risk.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-4">
                  <div className="min-w-0 flex-1 basis-52"><Link className="font-medium" to={`/pull-requests/${p.id}`}>{titleOf(p)}</Link><div className="mt-0.5 text-muted">{p.repository.full_name}</div></div>
                  <span className="flex items-center gap-3 tabular-nums">
                    <span className="h-2 w-28 overflow-hidden rounded-full bg-line" aria-hidden><i className="block h-full rounded-full bg-critical" style={{ width: `${(p.analysis?.risk_score ?? 0) * 100}%` }} /></span>
                    <span><span className="sr-only">Score </span>{p.analysis?.risk_score?.toFixed(2)}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </Page>
  );
}

/** Of the first few high-risk pull requests, show the one that reaches the most code. */
function TopRisk({ open }: { open: PullRequest[] }) {
  const candidates = open.filter((p) => p.analysis).slice(0, 5);
  const results = useQueries({ queries: candidates.map((p) => {
    const path = `/analyses/${p.analysis!.id}`;
    return { queryKey: [path], queryFn: () => api<Analysis>(path) };
  }) });
  if (results.some((r) => r.isPending)) return <div className="min-h-72" />;
  const reach = (i: number) => results[i].data?.impact?.impacted.length ?? -1;
  const widest = candidates.map((_, i) => i).sort((a, b) => reach(b) - reach(a))[0];
  return widest !== undefined && reach(widest) >= 0 ? <TopRiskScene pr={candidates[widest]} analysis={results[widest].data!} /> : null;
}

function TopRiskScene({ pr, analysis }: { pr: PullRequest; analysis: Analysis }) {
  const navigate = useNavigate();
  const { nodes, edges } = useReach(analysis.changes?.symbols ?? [], analysis.impact!.impacted);
  return (
    <figure className="flex min-w-0 flex-col">
      <Graph3D className="h-72 sm:h-96" name="Code affected by a high-risk change" nodes={nodes} edges={edges} color={levelColor("HIGH")} spin replayable
        onSelect={(id) => navigate(`/dependencies${query({ repository: pr.repository.id, sha: analysis.head_sha, focus: id })}`)}
        fallback={<div className="py-6"><Reach impacted={analysis.impact!.impacted} level="HIGH" /></div>} />
      <figcaption className="relative px-6 pb-5 text-deep-muted">High risk: {titleOf(pr)}. The code it changes is in red, with the code that depends on it around it. Drag to turn.</figcaption>
    </figure>
  );
}
