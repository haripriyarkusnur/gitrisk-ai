import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Impacted, Level, SymbolChange } from "../services/api";
import type { SceneEdge, SceneHandle, SceneNode } from "./scene";

const COLOR: Record<Level, string> = { LOW: "#0aac23", MEDIUM: "#fbb315", HIGH: "#ef2f35" };
export const levelColor = (level: Level) => COLOR[level];

interface Props {
  nodes: SceneNode[]; edges: SceneEdge[]; layout?: "shells" | "layers"; color?: string; spin?: boolean; labelled?: boolean;
  onSelect?: (id: string) => void; fallback: ReactNode; className?: string; name?: string;
  /** Offer to play the change spreading outward. */
  replayable?: boolean;
  /** Selecting a node moves the camera to it. `onSelect` then becomes a button on its card. */
  fly?: boolean;
}

/** A graph you can turn. The 3D code loads only when a scene is shown, and `fallback` replaces it where 3D is unavailable. */
export function Graph3D({ nodes, edges, layout = "shells", color = "#4f86ff", spin = false, labelled = true, onSelect, fallback, className = "", name, replayable, fly }: Props) {
  const host = useRef<HTMLDivElement>(null), labels = useRef(new Map<string, HTMLElement>()), scene = useRef<SceneHandle | null>(null);
  const [failed, setFailed] = useState(false);
  const [ready, setReady] = useState(false);
  const [hover, setHover] = useState<string | null>(null);
  const [visited, setVisited] = useState<string | null>(null);
  const [caption, setCaption] = useState<{ text: string; playing: boolean } | null>(null);
  const [glow, setGlow] = useState(() => (localStorage.getItem("glow") ?? sessionStorage.getItem("glow")) !== "off");
  function select(id: string) {
    if (!fly) return onSelect?.(id);
    setVisited(id);
    scene.current?.flyTo(id);
  }
  const latest = useRef(select);
  useEffect(() => { latest.current = select; });
  const clickable = onSelect !== undefined;
  const key = JSON.stringify([nodes, edges]); // polling returns equal data in new objects; do not restart for that
  useEffect(() => {
    let left = false;
    import("./scene").then(({ startScene }) => {
      if (left || !host.current) return;
      scene.current = startScene(host.current, {
        nodes, edges, layout, mainColor: color, spin, labels: labels.current, onHover: setHover, onSelect: clickable ? (id) => latest.current(id) : undefined,
        onSlow: () => {
          if (localStorage.getItem("glow") === "on") return; // someone who chose glow keeps it
          sessionStorage.setItem("glow", "off");
          setGlow(false);
        },
      });
      setReady(true);
    }).catch(() => !left && setFailed(true));
    return () => { left = true; scene.current?.stop(); scene.current = null; setReady(false); setVisited(null); setCaption(null); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, layout, color, spin, clickable]);
  useEffect(() => { if (ready) scene.current?.glow(glow); }, [ready, glow]);
  // Changing the option acts at once: fly to the middle node, or open the graph of the one being visited.
  const flew = useRef(fly);
  useEffect(() => {
    if (flew.current === fly) return;
    flew.current = fly;
    const main = nodes.find((n) => n.main)?.id;
    if (fly && main) latest.current(main);
    else if (!fly && visited) {
      setVisited(null);
      if (visited === main) scene.current?.flyTo(null); else onSelect?.(visited);
    }
  }, [fly, nodes, visited, onSelect]);
  if (failed) return <>{fallback}</>;

  function replay() {
    setCaption({ text: "", playing: true });
    scene.current?.replay((level) => {
      const reached = nodes.filter((n) => n.level === level), names = reached.slice(0, 3).map((n) => n.label).join(", ") + (reached.length > 3 ? ` and ${reached.length - 3} more` : "");
      const affected = nodes.filter((n) => !n.main).length;
      setCaption(level === null ? { text: `The change reaches ${affected} piece${affected === 1 ? "" : "s"} of code.`, playing: false }
        : { text: level === 0 ? `The change: ${names}` : `Step ${level}: ${names}`, playing: true });
    });
  }
  function toggleGlow() {
    localStorage.setItem("glow", glow ? "off" : "on");
    setGlow(!glow);
  }
  const shown = nodes.find((n) => n.id === hover), card = nodes.find((n) => n.id === visited);
  const label = "absolute top-0 left-0 max-w-44 truncate rounded-md bg-[#0b1430]/75 px-1.5 py-0.5 font-mono text-[11px] whitespace-nowrap text-[#dbe5ff] transition-opacity duration-200";
  const control = "cursor-pointer rounded-lg border border-white/20 bg-[#0b1430]/80 px-3 py-1.5 font-medium text-white transition-colors hover:border-white/50 disabled:cursor-default disabled:opacity-60";
  return (
    <div ref={host} className={`relative overflow-hidden ${className}`} role={name ? "group" : undefined} aria-label={name} aria-hidden={name ? undefined : true}>
      {labelled && nodes.map((n) => {
        const attach = (element: HTMLElement | null) => { if (element) labels.current.set(n.id, element); else labels.current.delete(n.id); };
        return clickable
          ? <button key={n.id} ref={attach} type="button" aria-label={`${n.kind} ${n.id}`} title={n.id} className={`${label} cursor-pointer hover:bg-[#2f62e8] hover:text-white`} onClick={() => select(n.id)}>{n.label}</button>
          : <span key={n.id} ref={attach} className={`${label} pointer-events-none`}>{n.label}</span>;
      })}
      {name && ready && (
        <div className="absolute top-3 right-3 z-[1001] flex gap-2">
          {replayable && <button type="button" className={control} disabled={caption?.playing} onClick={replay}>{caption && !caption.playing ? "Play again" : "Play impact"}</button>}
          <button type="button" className={control} aria-pressed={glow} onClick={toggleGlow}>Glow {glow ? "on" : "off"}</button>
        </div>
      )}
      <div className="absolute bottom-3 left-3 z-[1001] max-w-[calc(100%-1.5rem)] text-white" aria-live="polite">
        {card ? (
          <div className="w-[23rem] max-w-full rounded-xl border border-white/20 bg-[#0b1430]/90 p-4">
            <p className="font-mono font-medium break-all">{card.label}</p>
            <p className="mt-1 text-xs break-all text-deep-muted">{card.kind}, {card.id}</p>
            <p className="mt-2">Uses {edges.filter((e) => e.source === card.id).length} and is used by {edges.filter((e) => e.target === card.id).length} in this graph.</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {!card.main && onSelect && <button type="button" className={control} onClick={() => onSelect(card.id)}>Show its graph</button>}
              <button type="button" className={control} onClick={() => { setVisited(null); scene.current?.flyTo(null); }}>Back to whole graph</button>
            </div>
          </div>
        ) : caption?.text ? <p className="rounded-lg bg-[#0b1430]/90 px-3 py-2 font-medium break-words">{caption.text}</p>
          : shown && <p className="pointer-events-none rounded-lg bg-[#0b1430]/85 px-3 py-1.5 text-xs break-all">{shown.kind}: {shown.id}</p>}
      </div>
    </div>
  );
}

// One change reaching the code around it. Decoration only, so it carries no names.
const SAMPLE = Array.from({ length: 25 }, (_, i) => ({ id: String(i), label: "", kind: i % 6 === 5 ? "endpoint" : i % 7 === 3 ? "class" : "function", level: i === 0 ? 0 : i < 7 ? 1 : i < 16 ? 2 : 3, main: i === 0 }));
const SAMPLE_EDGES = SAMPLE.slice(1).map((n, i) => ({ source: String(i < 6 ? 0 : i < 15 ? 1 + (i % 6) : 7 + (i % 9)), target: n.id }));
export const Decoration = ({ className, color = "#ef2f35" }: { className: string; color?: string }) =>
  <Graph3D className={className} nodes={SAMPLE} edges={SAMPLE_EDGES} color={color} spin labelled={false} fallback={null} />;

const LIMIT = 80;

/** The changed code in the middle, and what depends on it around it by distance. */
export function useReach(symbols: SymbolChange[], impacted: Impacted[]) {
  return useMemo(() => {
    const near = [...impacted].sort((a, b) => a.distance - b.distance).slice(0, LIMIT);
    const ids = new Set(near.map((i) => i.id));
    const origins = new Set(near.map((i) => i.path[0]?.id).filter((id) => id && !ids.has(id)));
    if (origins.size === 0 && symbols[0]) origins.add(symbols[0].id);
    const short = (id: string) => id.split("::").pop()!.replace("endpoint:", "");
    const nodes: SceneNode[] = [
      ...[...origins].slice(0, 5).map((id) => ({ id, label: short(id), kind: "changed", level: 0, main: true })),
      ...near.map((i) => ({ id: i.id, label: i.name, kind: i.kind, level: Math.min(Math.max(i.distance, 1), 4), inferred: i.provenance === "inferred" })),
    ];
    const known = new Set(nodes.map((n) => n.id));
    const edges = near.flatMap((i) => {
      const source = i.path[i.path.length - 2]?.id;
      return source && known.has(source) ? [{ source, target: i.id, inferred: i.provenance === "inferred" }] : [];
    });
    return { nodes, edges, hidden: impacted.length - near.length };
  }, [symbols, impacted]);
}
