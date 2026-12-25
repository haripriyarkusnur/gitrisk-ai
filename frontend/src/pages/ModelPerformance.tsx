import { Bars, ReliabilityChart } from "../components/charts";
import { Loading, Page, Panel, Tag, when } from "../components/ui";
import { useApi } from "../hooks/useApi";
import type { Models } from "../services/api";

const NAMES: Record<string, string> = { logistic_regression: "Logistic regression", xgboost: "XGBoost", heuristic: "Fixed rules" };

export default function ModelPerformance() {
  const { data, error } = useApi<Models>("/models");
  if (!data) return <Page title="Model performance"><Loading error={error} /></Page>;
  const model = data.versions.find((v) => v.version === data.active_version);
  if (!model) return <NoModel data={data} />;
  const chosen = model.results[model.algorithm].test, f = (v?: number) => v?.toFixed(3) ?? "n/a";
  return (
    <Page title="Model performance" aside={<code className="text-muted">{model.version}</code>}>
      <p>{data.scorer === "heuristic" ? "Changes are scored by fixed rules. The model runs alongside for comparison." : "Changes are scored by this model."}</p>
      <Panel title="Results on the newest 20% of deployments" note={`${model.split.test.rows} rows, ${(model.test_base_rate * 100).toFixed(1)}% of them failures. A random ranking would score a PR-AUC of ${model.test_base_rate.toFixed(3)}.`} flush>
        <table className="table stack tabular-nums">
          <thead><tr><th>Method</th><th>PR-AUC (95% interval)</th><th>Precision</th><th>Recall</th><th>F1</th><th>Brier</th><th>Calibration error</th></tr></thead>
          <tbody>
            {Object.entries(model.results).map(([name, { test: t }]) => (
              <tr key={name}>
                <td>{NAMES[name] ?? name} {name === model.algorithm && <Tag>Active</Tag>}</td>
                <td data-label="PR-AUC">{f(t.pr_auc)} ({f(t.pr_auc_low)} to {f(t.pr_auc_high)})</td><td data-label="Precision">{f(t.precision)}</td><td data-label="Recall">{f(t.recall)}</td><td data-label="F1">{f(t.f1)}</td><td data-label="Brier">{f(t.brier)}</td><td data-label="Calibration">{f(t.ece)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title="Calibration">{chosen.reliability && <ReliabilityChart bins={chosen.reliability} />}</Panel>
        <Panel title="What drives predictions" note="Mean absolute SHAP value, in log-odds.">
          <Bars rows={Object.entries(model.importance).map(([k, v]) => ({ label: model.features[k], value: v }))} />
        </Panel>
      </div>
      <Panel title="What it predicts"><p className="max-w-prose">{model.target_definition}</p></Panel>
      <Panel title="Your changes compared with the training data" note="The only part of this page that uses your company's data.">
        {data.drift?.status === "insufficient_data" ? <p>{data.drift.observations} analyses in the last 30 days. At least {data.drift.required} are needed to check drift.</p>
          : data.drift && <><p className="mb-3">{data.drift.status === "shifted" ? "Recent changes differ from the training data. Values above 0.2 mark a notable shift." : "Recent changes resemble the training data."}</p><Bars rows={Object.entries(data.drift.features).map(([k, v]) => ({ label: model.features[k], value: v }))} /></>}
      </Panel>
      <Panel title="Versions" flush>
        <table className="table stack">
          <thead><tr><th>Version</th><th>Trained</th><th>Data</th><th>Features</th><th>Test PR-AUC</th></tr></thead>
          <tbody>{data.versions.map((v) => <tr key={v.version}><td><code>{v.version}</code></td><td data-label="Trained">{when(v.created_at)}</td><td data-label="Data">{v.data_source}</td><td data-label="Features">{v.feature_version}</td><td data-label="Test PR-AUC">{f(v.results[v.algorithm].test.pr_auc)}</td></tr>)}</tbody>
        </table>
      </Panel>
    </Page>
  );
}

/** Until there is a model trained on real outcomes: how scoring works today, and this company's own records. */
function NoModel({ data }: { data: Models }) {
  const { deployments, failures } = data.recorded;
  return (
    <Page title="Model">
      <Panel title="No trained model yet">
        <p className="max-w-prose">Your code changes are scored by the fixed rules below, applied to your real code. A model that learns from your own releases needs a history of real deployments and which of them caused problems.</p>
        <dl className="mt-5 flex flex-wrap gap-x-12 gap-y-4">
          {[["Deployments recorded", deployments], ["Of those, failed", failures]].map(([label, value]) => (
            <div key={label} className="flex flex-col-reverse"><dt className="text-muted">{label}</dt><dd className="text-4xl font-semibold tabular-nums">{value}</dd></div>
          ))}
        </dl>
      </Panel>
      <Panel title="How the risk score works today" note="The most each rule can add on its own, from 0 to 1. Only rules that apply to a change count.">
        <Bars rows={[...data.rules].sort((a, b) => b.weight - a.weight).map((r) => ({ label: r.label, value: r.weight }))} />
      </Panel>
    </Page>
  );
}
