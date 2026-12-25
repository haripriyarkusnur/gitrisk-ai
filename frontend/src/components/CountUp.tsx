import { useEffect, useRef, useState } from "react";

/** A number that counts to its value. Screen readers and reduced motion get the final value at once. */
export function CountUp({ value }: { value: number }) {
  const [shown, setShown] = useState(0);
  const from = useRef(0);
  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) { setShown(value); return; }
    const start = performance.now(), first = from.current;
    let frame = requestAnimationFrame(function step(time) {
      const at = Math.min(Math.max((time - start) / 700, 0), 1);
      from.current = Math.round(first + (value - first) * (1 - (1 - at) ** 3));
      setShown(from.current);
      if (at < 1) frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [value]);
  return <><span aria-hidden>{shown}</span><span className="sr-only">{value}</span></>;
}
