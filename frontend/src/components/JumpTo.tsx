import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import { query, titleOf, type PullRequest } from "../services/api";

/** Ctrl+K: go to any page or pull request from anywhere. */
export function JumpTo({ pages }: { pages: string[][] }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const listen = (event: globalThis.KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setOpen(true); }
    };
    addEventListener("keydown", listen);
    return () => removeEventListener("keydown", listen);
  }, []);
  return (
    <>
      <button className="flex w-full cursor-pointer items-center justify-between rounded-xl border border-white/15 bg-white/5 px-3 py-2 hover:border-white/40 hover:text-white" onClick={() => setOpen(true)}>
        Jump to… <kbd className="font-mono text-xs">Ctrl K</kbd>
      </button>
      {open && <Finder pages={pages} close={() => setOpen(false)} />}
    </>
  );
}

function Finder({ pages, close }: { pages: string[][]; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null), navigate = useNavigate();
  const [text, setText] = useState(""), [chosen, setChosen] = useState(0);
  const found = useApi<{ items: PullRequest[] }>(`/pull-requests${query({ q: text })}`, undefined, true);
  useEffect(() => { dialog.current?.showModal(); }, []);
  const items = [
    ...pages.filter(([, label]) => label.toLowerCase().includes(text.trim().toLowerCase())).map(([to, label]) => ({ to, label, detail: "Page" })),
    ...(found.data?.items ?? []).slice(0, 8).map((p) => ({ to: `/pull-requests/${p.id}`, label: titleOf(p), detail: p.repository.full_name })),
  ];
  const at = Math.min(chosen, items.length - 1);
  const go = (to: string) => { close(); navigate(to); };
  function keys(event: KeyboardEvent) {
    const move = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (move && items.length) {
      event.preventDefault();
      const next = (at + move + items.length) % items.length;
      setChosen(next);
      document.getElementById(`jump-${next}`)?.scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter" && items[at]) { event.preventDefault(); go(items[at].to); }
  }
  return (
    <dialog ref={dialog} aria-label="Jump to" onClose={close} onClick={(e) => e.target === dialog.current && close()}
      className="card mx-auto mt-[12vh] w-[min(36rem,calc(100vw-2rem))] overflow-hidden text-ink backdrop:bg-black/60 backdrop:backdrop-blur-sm">
      <input autoFocus className="w-full border-b border-line bg-transparent px-5 py-4 text-base !outline-none" placeholder="Type a page, or the number or title of a report" aria-label="Page or report"
        role="combobox" aria-expanded aria-controls="jump-list" aria-activedescendant={items[at] && `jump-${at}`} value={text} onChange={(e) => { setText(e.target.value); setChosen(0); }} onKeyDown={keys} />
      <ul id="jump-list" role="listbox" aria-label="Matches" className="max-h-[50vh] overflow-y-auto p-2">
        {items.map((item, i) => (
          <li key={item.to} id={`jump-${i}`} role="option" aria-selected={i === at} className={`flex cursor-pointer items-baseline justify-between gap-4 rounded-lg px-3 py-2.5 ${i === at ? "bg-[#2f62e8] text-white" : ""}`}
            onMouseMove={() => setChosen(i)} onClick={() => go(item.to)}>
            <span className="min-w-0 truncate font-medium">{item.label}</span><span className={`shrink-0 text-xs ${i === at ? "" : "text-muted"}`}>{item.detail}</span>
          </li>
        ))}
        {items.length === 0 && <li className="px-3 py-6 text-center text-muted">{found.isFetching ? "Searching…" : "Nothing matches."}</li>}
      </ul>
    </dialog>
  );
}
