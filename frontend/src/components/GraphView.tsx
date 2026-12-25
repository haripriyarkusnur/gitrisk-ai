import type { GraphData, GraphNode } from "../services/api";

const COLUMN = 250, ROW = 46, BOX_W = 200, BOX_H = 34;

/** Columns by distance: what the focus uses on the left, what depends on it on the right. */
export function GraphView({ data, focus, onSelect }: { data: GraphData; focus: string; onSelect: (id: string) => void }) {
  const columns = new Map<number, GraphNode[]>();
  for (const node of data.nodes) columns.set(node.level ?? 0, [...(columns.get(node.level ?? 0) ?? []), node]);
  const levels = [...columns.keys()].sort((a, b) => a - b);
  const tallest = Math.max(...[...columns.values()].map((c) => c.length));
  const position = new Map<string, { x: number; y: number }>();
  levels.forEach((level, i) => {
    const nodes = columns.get(level)!.sort((a, b) => a.id.localeCompare(b.id));
    nodes.forEach((n, j) => position.set(n.id, { x: 10 + i * COLUMN, y: 30 + (j + (tallest - nodes.length) / 2) * ROW }));
  });
  const width = levels.length * COLUMN - (COLUMN - BOX_W) + 20, height = 40 + tallest * ROW;
  const heading = (level: number) =>
    level === 0 ? "Selected" : level > 0 ? `Depends on it (${level} step${level > 1 ? "s" : ""})` : `It uses (${-level} step${level < -1 ? "s" : ""})`;
  return (
    <svg width={width} height={height} role="group" aria-label="Dependency graph">
      <defs>
        <marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 8 4 0 8z" fill="var(--muted)" /></marker>
      </defs>
      {levels.map((level, i) => <text key={level} x={10 + i * COLUMN} y={16} fontSize="12" fill="var(--muted)">{heading(level)}</text>)}
      {data.edges.map((e) => {
        const a = position.get(e.source)!, b = position.get(e.target)!;
        const right = a.x > b.x, same = a.x === b.x;
        const x1 = a.x + (right ? 0 : BOX_W), x2 = b.x + (right || same ? BOX_W : 0);
        const y1 = a.y + BOX_H / 2, y2 = b.y + BOX_H / 2, bend = same ? 40 : (x2 - x1) / 2;
        const path = same ? `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 + bend} ${y2} ${x2} ${y2}` : `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`;
        return (
          <path key={`${e.source}${e.target}${e.kind}`} d={path} fill="none" stroke="var(--muted)" strokeWidth="1.25" opacity="0.6"
            strokeDasharray={e.provenance === "inferred" ? "5 4" : undefined} markerEnd="url(#arrow)">
            <title>{`${e.source} ${e.kind} ${e.target} (${e.provenance})`}</title>
          </path>
        );
      })}
      {data.nodes.map((n) => {
        const p = position.get(n.id)!, selected = n.id === focus;
        const name = n.name.length > 27 ? `…${n.name.slice(-26)}` : n.name;
        return (
          <g key={n.id} transform={`translate(${p.x} ${p.y})`} role="button" tabIndex={0} aria-label={`${n.kind} ${n.id}`} className="cursor-pointer"
            onClick={() => onSelect(n.id)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect(n.id)}>
            <title>{n.id}</title>
            <rect width={BOX_W} height={BOX_H} rx="8" fill={selected ? "var(--deep)" : "var(--surface)"} stroke={selected ? "var(--deep-accent)" : "var(--line)"} strokeWidth="1.5" className={selected ? "" : "hover:stroke-accent"} />
            <text x="9" y="14" fontSize="12" fontWeight="500" fill={selected ? "#fff" : "var(--ink)"} textDecoration={n.removed ? "line-through" : undefined}>{name}</text>
            <text x="9" y="27" fontSize="10" fill={selected ? "var(--deep-muted)" : "var(--muted)"}>{n.is_test ? "test " : ""}{n.kind}</text>
          </g>
        );
      })}
    </svg>
  );
}
