import { useState } from "react";
import type { Impacted, Level } from "../services/api";

const SIZE = 300, CENTER = SIZE / 2, RINGS = 4, PER_RING = 28;
const COLOR: Record<Level, string> = { LOW: "var(--good)", MEDIUM: "var(--warning)", HIGH: "var(--critical)" };

/** The change in the middle, and the code that depends on it in rings by distance. The table on the page lists the same items. */
export function Reach({ impacted, level }: { impacted: Impacted[]; level: Level }) {
  const [hover, setHover] = useState<Impacted | null>(null);
  const ring = (i: Impacted) => Math.min(Math.max(i.distance, 1), RINGS);
  const outer = Math.max(1, ...impacted.map(ring));
  const radius = (r: number) => 28 + (r / outer) * (CENTER - 42);
  const place = new Map<string, { x: number; y: number; angle: number }>();
  const drawn: Impacted[] = [];
  for (let r = 1; r <= outer; r++) {
    const parent = (i: Impacted) => place.get(i.path[i.path.length - 2]?.id)?.angle ?? 0;
    const items = impacted.filter((i) => ring(i) === r).sort((a, b) => parent(a) - parent(b)).slice(0, PER_RING);
    items.forEach((item, n) => {
      const angle = ((n + 0.5) / items.length) * 2 * Math.PI + r * 0.35;
      place.set(item.id, { x: CENTER + radius(r) * Math.cos(angle), y: CENTER + radius(r) * Math.sin(angle), angle });
      drawn.push(item);
    });
  }
  const hidden = impacted.length - drawn.length;
  return (
    <figure className="mx-auto w-full max-w-72">
      <svg viewBox={`0 0 ${SIZE} ${SIZE}`} className="w-full" role="img" aria-label={`${impacted.length} pieces of code depend on this change, up to ${outer} steps away`}>
        {Array.from({ length: outer }, (_, i) => <circle key={i} cx={CENTER} cy={CENTER} r={radius(i + 1)} fill="none" stroke="var(--deep-line)" strokeDasharray="2 5" />)}
        {drawn.map((i) => {
          const from = place.get(i.path[i.path.length - 2]?.id) ?? { x: CENTER, y: CENTER }, to = place.get(i.id)!;
          return <line key={i.id} x1={from.x} y1={from.y} x2={to.x} y2={to.y} stroke={hover === i ? "#fff" : "var(--deep-accent)"} strokeOpacity={hover === i ? 0.9 : 0.35} strokeDasharray={i.provenance === "inferred" ? "4 4" : undefined} />;
        })}
        <circle cx={CENTER} cy={CENTER} r="24" fill={COLOR[level]} opacity="0.22" />
        <circle cx={CENTER} cy={CENTER} r="13" fill={COLOR[level]} stroke="var(--deep)" strokeWidth="2" />
        {drawn.map((i) => {
          const p = place.get(i.id)!;
          return (
            <g key={i.id} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <circle cx={p.x} cy={p.y} r="13" fill="transparent" />
              <circle className="grow" style={{ transformBox: "fill-box", animationDelay: `${ring(i) * 110}ms` }} cx={p.x} cy={p.y} r={hover === i ? 8 : 6}
                fill={i.provenance === "inferred" ? "var(--deep)" : "var(--deep-accent)"} stroke={i.provenance === "inferred" ? "var(--deep-accent)" : "var(--deep)"} strokeWidth="2" />
            </g>
          );
        })}
      </svg>
      <figcaption className="mt-1 min-h-10 text-center text-deep-muted">
        {hover ? <><span className="font-mono text-xs break-all text-white">{hover.name}</span><br />{hover.kind}, {hover.distance} step{hover.distance === 1 ? "" : "s"} from the change</>
          : impacted.length === 0 ? "Nothing in the graph depends on this change."
            : <>Each ring is one step further from the change.{hidden > 0 && ` ${hidden} more are in the table.`}</>}
      </figcaption>
    </figure>
  );
}
