import type { AnalysisSummary } from "../services/api";
import { Hero } from "./ui";

const STAGES = [
  ["reading", "Reading the code"], ["mapping", "Mapping what depends on it"], ["scoring", "Scoring the risk"],
  ["writing", "Writing and checking the report"], ["publishing", "Publishing the result"],
];

/** The step the server reports for a queued or running analysis. */
export function Progress({ analysis }: { analysis: AnalysisSummary }) {
  const current = analysis.status === "running" ? STAGES.findIndex(([key]) => key === analysis.stage) : -1;
  return (
    <Hero className="!p-6 sm:!p-8">
      <h2 className="text-xl font-semibold" role="status">{current < 0 ? (analysis.status === "queued" ? "Waiting to start" : "The analysis is in progress") : STAGES[current][1]}</h2>
      <p className="mt-1 text-deep-muted">This page updates by itself.</p>
      <ol className="mt-6 grid gap-4 md:grid-cols-5">
        {STAGES.map(([key, label], i) => (
          <li key={key} className={`flex items-center gap-3 md:flex-col md:items-start ${i > current ? "text-deep-muted" : ""}`} aria-current={i === current ? "step" : undefined}>
            <span aria-hidden className={`flex size-8 shrink-0 items-center justify-center rounded-full border font-semibold ${i < current ? "border-transparent bg-[#2f62e8]" : i === current ? "working border-[#8fb0ff] bg-[#1c2b55]" : "border-deep-line"}`}>{i < current ? "✓" : i + 1}</span>
            <span className={i === current ? "font-medium" : ""}>{label}{i < current && <span className="sr-only">, done</span>}</span>
          </li>
        ))}
      </ol>
    </Hero>
  );
}
