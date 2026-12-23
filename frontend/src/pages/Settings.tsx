import { useSearchParams } from "react-router-dom";
import { Loading, Notice, Page, Panel, when } from "../components/ui";
import { useApi } from "../hooks/useApi";
import type { Settings as Data, User } from "../services/api";

export default function Settings({ user }: { user: User }) {
  const [params] = useSearchParams();
  const { data, error } = useApi<Data>("/settings");
  if (!data) return <Page title="Settings"><Loading error={error} /></Page>;
  const rows = [
    ["Risk score", data.risk_scorer === "heuristic" ? "Fixed rules" : "Trained model"],
    ["Report text", data.llm ?? "Fixed template (no AI provider is configured)"],
    ["Incident search", data.embedder.startsWith("hashing") ? "Matches shared words (offline)" : data.embedder],
    ["Dependency graph", data.graph_backend === "neo4j" ? "Neo4j" : "Database snapshot"],
    ["Job queue", data.task_backend === "celery" ? "Celery" : "In process (development)"],
  ];
  return (
    <Page title="Settings">
      {params.get("error") && <Notice tone="error">{params.get("error")}</Notice>}
      {params.get("connected") && <Notice>GitHub is connected. New pull requests will be analyzed automatically.</Notice>}
      <Panel title="GitHub">
        {data.installations.length > 0 && <ul className="mb-3 space-y-1">{data.installations.map((i) => <li key={i.id}>{i.account}, connected {when(i.created_at)}</li>)}</ul>}
        {!data.github_configured ? <p className="max-w-prose">This server has no GitHub App credentials yet. Follow docs/DEPLOYMENT.md to create the app and set them.</p>
          : user.role === "admin" ? <a className="button primary inline-block hover:no-underline" href="/api/github/install">Connect GitHub</a> : <p>An admin can connect more repositories.</p>}
      </Panel>
      <Panel title="How this server is configured" note="These values come from environment variables.">
        <dl className="grid grid-cols-[10rem_1fr] gap-y-2">{rows.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd>{v}</dd></div>)}</dl>
      </Panel>
    </Page>
  );
}
