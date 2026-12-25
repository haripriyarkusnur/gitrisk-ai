import { useState } from "react";
import type { Level, Overview, TestMetrics } from "../services/api";

const LEVELS: { key: Level; label: string; color: string }[] = [
  { key: "LOW", label: "Low", color: "var(--good)" },
  { key: "MEDIUM", label: "Medium", color: "var(--warning)" },
  { key: "HIGH", label: "High", color: "var(--critical)" },
];
const day = (d: string) => new Date(`${d}T12:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });

/** Pull requests per day, stacked by risk level. */
export function TrendChart({ trend }: { trend: Overview["trend"] }) {
  const [hover, setHover] = useState<number | null>(null);
  const width = 720, height = 200, left = 28, bottom = 36, top = 14;
  const totals = trend.map((t) => t.LOW + t.MEDIUM + t.HIGH);
  const step = Math.max(1, Math.ceil(Math.max(...totals) / 4));
  const max = step * 4;
  const slot = (width - left) / trend.length, bar = Math.min(24, slot - 3);
  const y = (v: number) => top + (height - top - bottom) * (1 - v / max);
  const point = hover === null ? null : trend[hover];
  return (
    <figure className="chart">
      <div className="mb-2 flex flex-wrap gap-4 text-muted">
        {LEVELS.map((l) => (
          <span key={l.key} className="flex items-center gap-1.5"><i className="size-2.5 rounded-sm" style={{ background: l.color }} />{l.label}</span>
        ))}
        <span className="ml-auto min-h-5 text-ink" aria-live="polite">
          {point && `${day(point.date)}: ${LEVELS.map((l) => `${point[l.key]} ${l.label.toLowerCase()}`).join(", ")}`}
        </span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full" role="img" aria-label="Pull requests analyzed per day by risk level" onMouseLeave={() => setHover(null)}>
        {[0, 1, 2, 3, 4].map((i) => (
          <g key={i}>
            <line x1={left} x2={width} y1={y(i * step)} y2={y(i * step)} stroke="var(--line)" />
            <text x={left - 6} y={y(i * step) + 4} textAnchor="end" className="chart-label" fontSize="11" fill="var(--muted)">{i * step}</text>
          </g>
        ))}
        {trend.map((t, i) => {
          let base = 0;
          const x = left + i * slot + (slot - bar) / 2;
          return (
            <g key={t.date} onMouseEnter={() => setHover(i)}>
              <rect x={left + i * slot} y={top} width={slot} height={height - top - bottom} fill="var(--ink)" opacity={hover === i ? 0.05 : 0} />
              {LEVELS.map((l) => {
                const from = base;
                base += t[l.key];
                const h = y(from) - y(base);
                return h > 0 && <rect key={l.key} x={x} y={y(base)} width={bar} height={Math.max(h - 2, 1)} rx={2} fill={l.color} />;
              })}
              {i % Math.ceil(trend.length / 7) === 0 && (
                <text x={left + i * slot + slot / 2} y={height - 5} textAnchor="middle" className="chart-label" fontSize="11" fill="var(--muted)">{day(t.date)}</text>
              )}
            </g>
          );
        })}
      </svg>
      <details className="mt-2 text-muted">
        <summary className="cursor-pointer">Show as a table</summary>
        <table className="table mt-3 text-ink">
          <thead><tr><th>Day</th>{LEVELS.map((l) => <th key={l.key}>{l.label}</th>)}</tr></thead>
          <tbody>
            {trend.filter((_, i) => totals[i] > 0).map((t) => (
              <tr key={t.date}><td>{day(t.date)}</td>{LEVELS.map((l) => <td key={l.key}>{t[l.key]}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

/** Predicted probability against observed frequency. Points on the diagonal are well calibrated. */
export function ReliabilityChart({ bins }: { bins: NonNullable<TestMetrics["reliability"]> }) {
  const [hover, setHover] = useState<number | null>(null);
  const size = 260, pad = 36;
  const max = Math.ceil(Math.max(...bins.flatMap((b) => [b.predicted, b.observed])) * 10) / 10;
  const x = (v: number) => pad + (v / max) * (size - pad - 10);
  const y = (v: number) => size - pad - (v / max) * (size - pad - 10);
  const percent = (v: number) => `${Math.round(v * 1000) / 10}%`;
  const point = hover === null ? null : bins[hover];
  return (
    <figure>
      <svg viewBox={`0 0 ${size} ${size}`} className="w-full max-w-80" role="img" aria-label="Calibration: predicted risk against observed failure rate">
        {[0, 0.5, 1].map((f) => (
          <g key={f} fontSize="10" fill="var(--muted)">
            <line x1={pad} x2={size - 10} y1={y(max * f)} y2={y(max * f)} stroke="var(--line)" />
            <text x={pad - 5} y={y(max * f) + 3} textAnchor="end">{percent(max * f)}</text>
            <text x={x(max * f)} y={size - pad + 14} textAnchor="middle">{percent(max * f)}</text>
          </g>
        ))}
        <line x1={x(0)} y1={y(0)} x2={x(max)} y2={y(max)} stroke="var(--muted)" strokeDasharray="4 4" />
        <polyline points={bins.map((b) => `${x(b.predicted)},${y(b.observed)}`).join(" ")} fill="none" stroke="var(--series)" strokeWidth="2" />
        {bins.map((b, i) => (
          <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <circle cx={x(b.predicted)} cy={y(b.observed)} r="11" fill="transparent" />
            <circle cx={x(b.predicted)} cy={y(b.observed)} r="4" fill="var(--series)" stroke="var(--surface)" strokeWidth="2" />
          </g>
        ))}
        <text x={(size + pad) / 2} y={size - 5} textAnchor="middle" fontSize="11" fill="var(--muted)">Predicted</text>
        <text transform={`translate(9 ${(size - pad) / 2}) rotate(-90)`} textAnchor="middle" fontSize="11" fill="var(--muted)">Observed</text>
      </svg>
      <figcaption className="min-h-10 text-muted">
        {point ? `${point.count} rows: predicted ${percent(point.predicted)}, observed ${percent(point.observed)}` : "The dashed line marks perfect calibration."}
      </figcaption>
    </figure>
  );
}

export function Bars({ rows, signed }: { rows: { label: string; value: number; detail?: string }[]; signed?: boolean }) {
  const max = Math.max(...rows.map((r) => Math.abs(r.value)), 1e-9);
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.label}>
          <div className="flex justify-between gap-3">
            <span>{r.label}{r.detail && <span className="text-muted"> ({r.detail})</span>}</span>
            <span className="tabular-nums text-muted">{signed && r.value > 0 ? "+" : ""}{r.value.toFixed(2)}</span>
          </div>
          <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-line">
            <div className="h-full rounded-full" style={{ width: `${(Math.abs(r.value) / max) * 100}%`, background: r.value < 0 ? "var(--muted)" : "var(--series)" }} />
          </div>
        </li>
      ))}
    </ul>
  );
}
