import { useCallback, useEffect, useState } from "react";

import { duration } from "@/lib/tokens";

const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Step state for "Play the reasoning". Reduced motion never advances on its own. */
export function usePlay(count: number) {
  const [active, setActive] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const start = useCallback(() => {
    setActive(1);
    setPlaying(!reduced());
  }, []);
  const stop = useCallback(() => {
    setActive(null);
    setPlaying(false);
  }, []);
  const step = useCallback(
    (d: number) => {
      setPlaying(false);
      setActive((a) => Math.max(1, Math.min(count, (a ?? 0) + d)));
    },
    [count],
  );
  // Playing stops by itself on the last hop; no state is set inside the effect.
  const running = playing && active !== null && active < count;
  useEffect(() => {
    if (!running) return;
    const h = window.setTimeout(() => {
      setActive((a) => (a === null ? null : a + 1));
    }, duration("dur-play-hop"));
    return () => {
      window.clearTimeout(h);
    };
  }, [running, active]);
  return { active, playing: running, start, stop, step, toggle: () => setPlaying((p) => !p && !reduced()) };
}
