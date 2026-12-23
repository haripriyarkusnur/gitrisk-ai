import { Link } from "react-router-dom";
import { TrendChart } from "../components/charts";
import { Empty, Loading, Page, Panel, Risk } from "../components/ui";
import { useApi } from "../hooks/useApi";
import type { Level, Overview as Data } from "../services/api";

export default function Overview() {
  const { data, error } = useApi<Data>("/overview", () => 15000);
  if (!data) return <Page title="Overview"><Loading error={error} /></Page>;
  const waiting = (data.statuses.queued ?? 0) + (data.statuses.running ?? 0) + (data.statuses.retrying ?? 0);
  return (
    <Page title="Overview" aside={<span className="text-muted">Last {data.days} days</span>}>
      <div className="grid gap-5 lg:grid-cols-[15rem_1fr]">
        <Panel title="Pull requests analyzed">
          <p className="text-4xl font-semibold">{data.analyzed}</p>
          <ul className="mt-3 space-y-1.5">
            {(["HIGH", "MEDIUM", "LOW"] as Level[]).map((level) => (
              <li key={level}><Link className="flex justify-between !text-ink" to={`/pull-requests?risk=${level}`}><Risk level={level} /><span className="tabular-nums">{data.levels[level]}</span></Link></li>
            ))}
          </ul>
          <p className="mt-3 text-muted">{waiting} in progress, {data.statuses.failed ?? 0} failed</p>
        </Panel>
        <Panel title="Risk by day"><TrendChart trend={data.trend} /></Panel>
      </div>
      <Panel title="Highest risk now" flush>
        {data.high_risk.length === 0 ? <Empty>No open result is rated high risk.</Empty> : (
          <table className="table">
            <thead><tr><th>Pull request</th><th>Repository</th><th>Score</th></tr></thead>
            <tbody>
              {data.high_risk.map((p) => (
                <tr key={p.id}>
                  <td><Link to={`/pull-requests/${p.id}`}>#{p.number} {p.title}</Link></td>
                  <td>{p.repository.full_name}</td>
                  <td className="tabular-nums">{p.analysis?.risk_score?.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </Page>
  );
}
