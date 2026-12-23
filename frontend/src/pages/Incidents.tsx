import { useState } from "react";
import { Empty, Loading, Page, Panel, Tag, when } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { query, type Incident } from "../services/api";

export default function Incidents() {
  const [draft, setDraft] = useState("");
  const [q, setQ] = useState("");
  const { data, error } = useApi<Incident[]>(`/incidents${query({ q })}`);
  return (
    <Page title="Incident history">
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setQ(draft); }}>
        <input className="field w-full max-w-md" type="search" aria-label="Describe a problem" placeholder="Describe a problem to find similar incidents" value={draft} onChange={(e) => { setDraft(e.target.value); if (!e.target.value) setQ(""); }} />
        <button className="button">Search</button>
      </form>
      {!data ? <Loading error={error} /> : data.length === 0 ? <Panel><p className="text-muted">{q ? "No similar incident is recorded." : "No incident is recorded. Add them through POST /api/incidents."}</p></Panel> : data.map((i) => (
        <Panel key={i.id} title={`${i.incident_id}: ${i.title}`}>
          <div className="mb-2 flex flex-wrap gap-2">
            <Tag>{i.severity}</Tag><Tag>{i.incident_type}</Tag>{i.component && <Tag>{i.component}</Tag>}{i.is_synthetic && <Tag>Simulated</Tag>}
            {i.similarity !== undefined && <Tag>Similarity {i.similarity.toFixed(2)}</Tag>}
          </div>
          <div className="max-w-prose space-y-1">
            <p>{i.description}</p>
            {i.root_cause && <p>Cause: {i.root_cause}</p>}
            {i.resolution && <p>Fix: {i.resolution}</p>}
            <p className="text-muted">{when(i.occurred_at)} {i.source_url && <a href={i.source_url} target="_blank" rel="noreferrer">Source</a>}</p>
          </div>
        </Panel>
      ))}
      {data?.length === 0 && q && <Empty>Try naming the component or the failure.</Empty>}
    </Page>
  );
}
