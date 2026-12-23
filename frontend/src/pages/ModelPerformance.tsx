import { Bars, ReliabilityChart } from "../components/charts";
import { Loading, Notice, Page, Panel, Tag, when } from "../components/ui";
import { useApi } from "../hooks/useApi";
import type { Models } from "../services/api";

const NAMES: Record<string, string> = { logistic_regression: "Logistic regression", xgboost: "XGBoost", heuristic: "Fixed rules" };

export default function ModelPerformance() {
  const { data, error } = useApi<Models>("/models");
  if (!data) return <Page title="Model performance"><Loading error={error} /></Page>;
  const model = data.versions.find((v) => v.version === data.active_version);
  if (!model) return <Page title="Model performance"><Notice>No model is registered.</Notice></Page>;
  const chosen = model.results[model.algorithm].test, f = (v?: number) => v?.toFixed(3) ?? "n/a";
  return (
    <Page title="Model performance" aside={<code className="text-muted">{model.version}</code>}>
      {model.is_synthetic && <Notice>This model was trained and tested on simulated deployments. These numbers show that the pipeline works. They do not predict accuracy on your deployments.</Notice>}
      <p>{data.scorer === "heuristic" ? "Pull requests are scored by fixed rules. The model runs alongside for comparison." : "Pull requests are scored by this model."}</p>
      <Panel title="Results on the newest 20% of deployments" note={`${model.split.test.rows} rows, ${(model.test_base_rate * 100).toFixed(1)}% of them failures. A random ranking would score a PR-AUC of ${model.test_base_rate.toFixed(3)}.`} flush>
        <table className="table tabular-nums">
          <thead><tr><th>Method</th><th>PR-AUC (95% interval)</th><th>Precision</th><th>Recall</th><th>F1</th><th>Brier</th><th>Calibration error</th></tr></thead>
          <tbody>
            {Object.entries(model.results).map(([name, { test: t }]) => (
              <tr key={name}>
                <td>{NAMES[name] ?? name} {name === model.algorithm && <Tag>Active</Tag>}</td>
                <td>{f(t.pr_auc)} ({f(t.pr_auc_low)} to {f(t.pr_auc_high)})</td><td>{f(t.precision)}</td><td>{f(t.recall)}</td><td>{f(t.f1)}</td><td>{f(t.brier)}</td><td>{f(t.ece)}</td>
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
      <Panel title="Input drift">
        {data.drift?.status === "insufficient_data" ? <p>{data.drift.observations} analyses in the last 30 days. At least {data.drift.required} are needed to check drift.</p>
          : data.drift && <><p className="mb-3">{data.drift.status === "shifted" ? "Recent pull requests differ from the training data. Values above 0.2 mark a notable shift." : "Recent pull requests resemble the training data."}</p><Bars rows={Object.entries(data.drift.features).map(([k, v]) => ({ label: model.features[k], value: v }))} /></>}
      </Panel>
      <Panel title="Versions" flush>
        <table className="table">
          <thead><tr><th>Version</th><th>Trained</th><th>Data</th><th>Features</th><th>Test PR-AUC</th></tr></thead>
          <tbody>{data.versions.map((v) => <tr key={v.version}><td><code>{v.version}</code></td><td>{when(v.created_at)}</td><td>{v.data_source}</td><td>{v.feature_version}</td><td>{f(v.results[v.algorithm].test.pr_auc)}</td></tr>)}</tbody>
        </table>
      </Panel>
    </Page>
  );
}
