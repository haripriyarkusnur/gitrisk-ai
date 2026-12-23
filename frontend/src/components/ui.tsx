import type { ReactNode } from "react";
import type { AnalysisSummary, Level } from "../services/api";

export function Page({ title, aside, children }: { title: ReactNode; aside?: ReactNode; children: ReactNode }) {
  return (
    <main className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6">
      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <h1 className="text-xl font-semibold">{title}</h1>
        {aside}
      </header>
      <div className="space-y-5">{children}</div>
    </main>
  );
}

export function Panel({ title, note, children, flush }: { title?: ReactNode; note?: ReactNode; children: ReactNode; flush?: boolean }) {
  return (
    <section className="min-w-0 rounded-lg border border-line bg-surface">
      {title && (
        <div className="px-4 pt-3.5 pb-2">
          <h2 className="font-semibold">{title}</h2>
          {note && <p className="mt-0.5 max-w-prose text-muted">{note}</p>}
        </div>
      )}
      <div className={flush ? "overflow-x-auto" : `px-4 pb-4 ${title ? "" : "pt-4"}`}>{children}</div>
    </section>
  );
}

const RISK: Record<Level, { icon: string; color: string; label: string }> = {
  LOW: { icon: "●", color: "var(--good)", label: "Low" },
  MEDIUM: { icon: "◆", color: "var(--warning)", label: "Medium" },
  HIGH: { icon: "▲", color: "var(--critical)", label: "High" },
};

export function Risk({ level, large }: { level: Level; large?: boolean }) {
  const risk = RISK[level];
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap font-medium ${large ? "text-lg" : ""}`}>
      <span aria-hidden style={{ color: risk.color }}>{risk.icon}</span>
      {risk.label}
    </span>
  );
}

const STATUS: Record<string, string> = {
  queued: "Waiting", running: "Analyzing", retrying: "Retrying", failed: "Failed", superseded: "Superseded", completed: "Completed",
};
export const isActive = (status?: string) => status === "queued" || status === "running" || status === "retrying";

export function Result({ analysis }: { analysis: AnalysisSummary | null }) {
  if (!analysis) return <span className="text-muted">Not analyzed</span>;
  if (analysis.status === "completed" && analysis.risk_level) return <Risk level={analysis.risk_level} />;
  return <span className="text-muted">{STATUS[analysis.status] ?? analysis.status}</span>;
}

export function Tag({ children }: { children: ReactNode }) {
  return <span className="whitespace-nowrap rounded border border-line px-1.5 py-0.5 text-xs text-muted">{children}</span>;
}

export const Sha = ({ value }: { value: string }) => <code title={value}>{value.slice(0, 10)}</code>;

export function Notice({ children, tone }: { children: ReactNode; tone?: "error" }) {
  return (
    <p role={tone === "error" ? "alert" : undefined}
      className={`rounded border-l-4 bg-surface px-3 py-2 ${tone === "error" ? "border-critical" : "border-[var(--warning)]"}`}>
      {children}
    </p>
  );
}

export function Loading({ error }: { error?: Error | null }) {
  return error ? <Notice tone="error">{error.message}</Notice> : <p className="text-muted">Loading…</p>;
}

export const Empty = ({ children }: { children: ReactNode }) => <p className="px-4 py-6 text-muted">{children}</p>;

export function when(value: string): string {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
