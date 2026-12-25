export type Level = "LOW" | "MEDIUM" | "HIGH";
export type Provenance = "observed" | "inferred";

export interface User { id: number; email: string; name: string; role: string; organization: string }

export interface AnalysisSummary {
  id: number; head_sha: string; run: number; status: string; stage?: string | null; is_current: boolean; risk_level: Level | null; risk_score: number | null;
  scorer_version: string | null; trigger: string; triggered_by: string; attempts: number; error: string | null; created_at: string;
  completed_at: string | null; duration_seconds: number | null;
}
export interface PullRequest {
  id: number; number: number; title: string; author: string; branch: string; base_branch: string; head_sha: string; url: string | null;
  updated_at: string; repository: { id: number; full_name: string; is_demo: boolean }; analysis: AnalysisSummary | null;
}
/** Projects can also be analyzed without a pull request. Their latest commit then has the number 0. */
export const titleOf = (p: PullRequest) => (p.number ? `#${p.number} ${p.title}` : `Latest commit: ${p.title}`);
export interface PullRequestDetail extends PullRequest { body: string; history: AnalysisSummary[] }

export interface PathStep { id: string; relation?: string; provenance?: Provenance; line?: number | null }
export interface Impacted {
  id: string; name: string; kind: string; file: string | null; component: string | null; distance: number; provenance: Provenance; path: PathStep[];
}
export interface SymbolChange {
  id: string; file: string; name: string; kind: string; change: string; start: number; end: number; changed_lines: number[][];
  complexity: number; complexity_before: number | null; params_added: string[]; params_removed: string[]; call_changes: string[]; is_test: boolean;
}
export interface Factor { feature: string; label: string; value: number | string | null; contribution: number }
export interface IncidentMatch {
  incident_id: string; title: string; component: string | null; root_cause: string | null; resolution: string | null; source_url: string | null;
  is_synthetic: boolean; similarity: number; comparability: "strong" | "partial" | "weak"; relevance: string;
}
export interface Report {
  summary: string; risk_level: Level; risk_score: number; findings: { statement: string; evidence: string[] }[];
  impacted_components: string[]; historical_incidents: IncidentMatch[];
  recommended_tests: { title: string; kind: string; target: string; reason: string; provenance: Provenance }[];
  evidence: { id: string; kind: string; text: string; provenance: string }[]; missing_evidence: string[]; limitations: string[]; written_by: string;
}
export interface Analysis extends AnalysisSummary {
  pull_request_id: number;
  changes: { files: { path: string; status: string; additions: number; deletions: number; analyzed: boolean }[]; symbols: SymbolChange[]; module_changes: { file: string; lines: number[][] }[] } | null;
  impact: { impacted: Impacted[]; broken_callers: { removed: string; caller: string; file: string; line: number }[] } | null;
  risk: {
    kind: "heuristic" | "model"; level: Level; score: number; version: string; factors: Factor[];
    model: { probability: number; level: Level; version: string; is_synthetic: boolean; factors: Factor[] } | null;
  } | null;
  report: Report | null;
}
export interface Comparison {
  previous: AnalysisSummary; latest: AnalysisSummary; score_change: number | null;
  components: Diff; symbols: Diff; tests: Diff; features: Record<string, [number | null, number | null]>;
}
export interface Diff { added: string[]; removed: string[] }
export interface Overview {
  days: number; analyzed: number; levels: Record<Level, number>; statuses: Record<string, number>;
  trend: ({ date: string } & Record<Level, number>)[]; high_risk: PullRequest[];
}
export interface Repository {
  id: number; full_name: string; active: boolean; restricted: boolean; is_demo: boolean; is_public_link: boolean; critical_paths: Record<string, number>;
  post_comment: boolean; granted_user_ids: number[];
}
export interface GraphNode {
  id: string; kind: string; name: string; file: string | null; line: number | null; component: string | null; is_test: boolean; removed: boolean; level?: number;
}
export interface GraphData { commit_sha: string | null; nodes: GraphNode[]; edges: { source: string; target: string; kind: string; provenance: Provenance; line: number | null }[] }
export interface Incident {
  id: number; incident_id: string; title: string; description: string; component: string | null; incident_type: string; severity: string;
  root_cause: string | null; resolution: string | null; source_url: string | null; occurred_at: string; is_synthetic: boolean; similarity?: number;
}
export interface TestMetrics {
  pr_auc: number; pr_auc_low: number; pr_auc_high: number; precision: number; recall: number; f1: number; threshold: number;
  brier?: number; ece?: number; reliability?: { predicted: number; observed: number; count: number }[];
}
export interface ModelVersion {
  version: string; algorithm: string; created_at: string; data_source: string; is_synthetic: boolean; feature_version: string;
  target_definition: string; test_base_rate: number; results: Record<string, { validation_pr_auc: number; test: TestMetrics }>;
  split: Record<string, { rows: number; positives: number; from: string; to: string }>; importance: Record<string, number>;
  features: Record<string, string>; limitations: string[];
}
export interface Models {
  scorer: string; active_version: string | null; versions: ModelVersion[];
  rules: { label: string; weight: number }[]; recorded: { deployments: number; failures: number };
  drift: { status: string; observations: number; required: number; features: Record<string, number> } | null;
}
export interface Settings {
  github_configured: boolean; github_app: { slug: string | null; source: "environment" | "settings" | null; can_manage: boolean; webhook_url: string }; installations: { id: number; account: string; created_at: string }[]; risk_scorer: string; llm: string | null;
  embedder: string; graph_backend: string; task_backend: string;
}
export interface AuditEvent { id: number; actor: string; action: string; detail: Record<string, unknown>; created_at: string }

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await response.json().then((b) => b.detail, () => null);
    const message = Array.isArray(detail) ? detail.map((d) => d.msg).join(". ") : detail;
    throw new ApiError(response.status, message ?? `The server returned an error (${response.status})`);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export function query(params: Record<string, string | number | undefined | null>): string {
  const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "");
  return entries.length ? `?${new URLSearchParams(entries.map(([k, v]) => [k, String(v)]))}` : "";
}
