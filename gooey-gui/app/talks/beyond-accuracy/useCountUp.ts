import { useEffect, useState } from "react";
import { prefersReducedMotion } from "./TalkDeck";

// long enough for a room to watch the number climb
const COUNT_MS = 1200;

/**
 * Counts from 0 up to `target` while `run` is true, easing out like `--gooey-ease-out`.
 * Under reduced motion it is the target at once; while `run` is false it is 0.
 */
export function useCountUp(target: number, run: boolean) {
  const [value, setValue] = useState(0);
  useEffect(() => {
    if (!run) {
      setValue(0);
      return;
    }
    if (prefersReducedMotion()) {
      setValue(target);
      return;
    }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / COUNT_MS);
      setValue(target * easeOut(t));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, run]);
  return value;
}

// quintic ease-out, close to cubic-bezier(0.22, 1, 0.36, 1)
function easeOut(t: number) {
  return 1 - Math.pow(1 - t, 5);
}
