import type { ReactNode } from "react";
import type { AnalysisSummary, Level } from "../services/api";

export function Page({ title, aside, children }: { title: ReactNode; aside?: ReactNode; children: ReactNode }) {
  return (
    <main className="enter mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 sm:py-8 xl:px-10">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <h1 className="min-w-0 text-2xl font-semibold break-words sm:text-3xl">{title}</h1>
        {aside}
      </header>
      <div className="space-y-5">{children}</div>
    </main>
  );
}

export function Panel({ title, note, children, flush }: { title?: ReactNode; note?: ReactNode; children: ReactNode; flush?: boolean }) {
  return (
    <section className="card min-w-0 overflow-hidden">
      {title && (
        <div className="px-5 pt-4 pb-3">
          <h2 className="text-base font-semibold">{title}</h2>
          {note && <p className="mt-0.5 max-w-prose text-muted">{note}</p>}
        </div>
      )}
      <div className={flush ? "overflow-x-auto" : `px-5 pb-5 ${title ? "" : "pt-5"}`}>{children}</div>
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
    <span className={`inline-flex items-center gap-1.5 rounded-full whitespace-nowrap font-medium ${large ? "px-3.5 py-1 text-base" : "px-2.5 py-0.5"}`}
      style={{ background: `color-mix(in srgb, ${risk.color} 16%, transparent)` }}>
      <span aria-hidden className={level === "LOW" ? "text-[1.15em] leading-none" : "text-[0.85em]"} style={{ color: risk.color }}>{risk.icon}</span>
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
  return <span className="whitespace-nowrap rounded-md border border-line bg-soft px-1.5 py-0.5 text-xs font-medium text-muted">{children}</span>;
}

export const Sha = ({ value }: { value: string }) => <code title={value}>{value.slice(0, 10)}</code>;

export function Notice({ children, tone }: { children: ReactNode; tone?: "error" }) {
  const color = tone === "error" ? "var(--critical)" : "var(--warning)";
  return (
    <p role={tone === "error" ? "alert" : undefined}
      className="flex gap-2.5 rounded-xl border px-4 py-3"
      style={{ borderColor: `color-mix(in srgb, ${color} 45%, var(--line))`, background: `color-mix(in srgb, ${color} 9%, var(--surface))` }}>
      <span aria-hidden className="mt-[0.4rem] size-2 shrink-0 rounded-full" style={{ background: color }} />
      <span className="min-w-0">{children}</span>
    </p>
  );
}

export function Loading({ error }: { error?: Error | null }) {
  return error ? <Notice tone="error">{error.message}</Notice> : (
    <div className="shimmer space-y-3" role="status">
      <span className="sr-only">Loading…</span>
      <div className="h-24 rounded-xl bg-line" /><div className="h-40 rounded-xl bg-line" />
    </div>
  );
}

export const Empty = ({ children }: { children: ReactNode }) => <p className="px-5 py-8 text-center text-muted">{children}</p>;

export function when(value: string): string {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** Navy panel for the one thing a page wants you to see first. */
export function Hero({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`hero on-deep min-w-0 p-6 ${className}`}>{children}</section>;
}
