import type { PointerEvent, ReactNode } from "react";

/** Leans its content toward the mouse. Touch screens and reduced motion keep it flat (see index.css). */
export function Tilt({ children, className = "" }: { children: ReactNode; className?: string }) {
  function move(event: PointerEvent<HTMLDivElement>) {
    const element = event.currentTarget, box = element.getBoundingClientRect();
    const x = (event.clientX - box.left) / box.width - 0.5, y = (event.clientY - box.top) / box.height - 0.5;
    element.style.setProperty("--tilt-x", `${-y * 12}deg`);
    element.style.setProperty("--tilt-y", `${x * 14}deg`);
  }
  function leave(event: PointerEvent<HTMLDivElement>) {
    event.currentTarget.style.setProperty("--tilt-x", "0deg");
    event.currentTarget.style.setProperty("--tilt-y", "0deg");
  }
  return <div className={`tilt ${className}`} onPointerMove={move} onPointerLeave={leave}>{children}</div>;
}
