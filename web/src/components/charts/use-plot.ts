import { useEffect, useRef, useState, type RefObject } from "react";

/** Width of an element, tracked with a ResizeObserver. */
export function useWidth<T extends HTMLElement>(): [RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.floor(entry.contentRect.width));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

/** Mount the figure `build` returns into `ref`, replacing it whenever `build` changes. */
export function usePlot(ref: RefObject<HTMLElement | null>, build: (() => Element | null) | null) {
  useEffect(() => {
    const host = ref.current;
    if (!host || !build) return;
    const figure = build();
    if (!figure) return;
    host.replaceChildren(figure);
    return () => figure.remove();
  }, [ref, build]);
}
