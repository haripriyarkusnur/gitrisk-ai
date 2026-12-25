const PATHS: Record<string, string> = {
  overview: "M3 13h6V3H3zM11 17h6V8h-6zM3 17h6v-2H3zM11 6h6V3h-6z",
  pulls: "M5 7v7M5 7a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm0 10a2 2 0 1 0 0-3.9A2 2 0 0 0 5 17zm10 0a2 2 0 1 0 0-3.9 2 2 0 0 0 0 3.9zm0-4V8a3 3 0 0 0-3-3H9m2-2L9 5l2 2",
  graph: "M10 7.5V10m0 0-4.5 3M10 10l4.5 3M10 7.5a2.2 2.2 0 1 0 0-4.5 2.2 2.2 0 0 0 0 4.5zM4 17a2.2 2.2 0 1 0 0-4.4A2.2 2.2 0 0 0 4 17zm12 0a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4z",
  incidents: "M10 3 2.5 16.5h15zM10 8.5v3.5M10 14.3v.1",
  model: "M3 3v14h14M6 13l3.5-4 3 2.5L17 5.5",
  organization: "M7.5 9.5a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM2 17c0-3 2.4-5 5.5-5s5.5 2 5.5 5M13.5 4a2.8 2.8 0 0 1 0 5.2M15 12.3c1.8.6 3 2.3 3 4.7",
  settings: "M3 6h8m4 0h2M3 14h2m4 0h8M13 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM7 16a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
};

export function Icon({ name }: { name: string }) {
  return (
    <svg viewBox="0 0 20 20" className="size-[1.15rem] shrink-0" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={PATHS[name]} />
    </svg>
  );
}

/** A change and the two things it reaches. */
export function Logo() {
  return (
    <span className="flex items-center gap-2.5 text-base font-semibold text-white">
      <svg viewBox="0 0 28 28" className="size-7" aria-hidden>
        <rect width="28" height="28" rx="8" fill="#2f62e8" />
        <path d="M10 14 19 8.5M10 14l9 5.5" stroke="#fff" strokeOpacity="0.6" strokeWidth="1.6" />
        <circle cx="9.5" cy="14" r="4" fill="#fff" /><circle cx="19.5" cy="8.5" r="2.4" fill="#fff" /><circle cx="19.5" cy="19.5" r="2.4" fill="#fff" />
      </svg>
      GitRisk AI
    </span>
  );
}
