import { Maximize, Minus, Plus } from "lucide-react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { IconButton } from "@/components/ui/icon-button";
import { cn } from "@/lib/cn";

const MIN = 0.35;
const MAX = 2.5;
const STEP = 1.25;
/** The least zoom a canvas opens at: below it the labels cannot be read, so a narrow screen opens here and pans instead. */
const READABLE = 0.8;

interface View {
  k: number;
  x: number;
  y: number;
}

const clamp = (k: number) => Math.min(MAX, Math.max(MIN, k));

/**
 * A canvas that zooms and pans, as a graph tool does: the wheel pans and Ctrl or ⌘ with the wheel (a trackpad pinch)
 * zooms at the pointer; a drag on the background pans; two fingers pinch. Zoom in, zoom out and fit sit in the corner,
 * and the canvas takes +, −, 0 and the arrows from the keyboard. The content keeps its own layout: growing it never moves
 * what is already drawn. A `header` (column titles) stays pinned to the top while the content pans under it, and the
 * frame clips rather than scrolls, so a control focused far down never carries the titles or the zoom controls away.
 */
export function ZoomPan({
  width,
  height,
  label,
  children,
  header,
  anchor = 0,
  className,
}: {
  width: number;
  height: number;
  label: string;
  children: ReactNode;
  /** Drawn at the content's scale and sideways position, pinned to the top; the content leaves its height free. */
  header?: { height: number; node: ReactNode };
  /** The content x a canvas too wide to read when fitted opens on (at the readable zoom); its left edge by default. */
  anchor?: number;
  className?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<View>({ k: 1, x: 0, y: 0 });
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const drag = useRef<{
    x: number;
    y: number;
    view: View;
    dist: number | null;
  } | null>(null);

  /** Zoom by `factor` about a point of the canvas (its centre by default). */
  const zoom = useCallback((factor: number, at?: { x: number; y: number }) => {
    const el = box.current;
    const px = at?.x ?? (el ? el.clientWidth / 2 : 0);
    const py = at?.y ?? (el ? el.clientHeight / 2 : 0);
    setView((v) => {
      const k = clamp(v.k * factor);
      return {
        k,
        x: px - ((px - v.x) * k) / v.k,
        y: py - ((py - v.y) * k) / v.k,
      };
    });
  }, []);

  const fit = useCallback(() => {
    const el = box.current;
    if (!el || !width || !height) return;
    const k = clamp(
      Math.min(el.clientWidth / width, el.clientHeight / height, 1),
    );
    setView({ k, x: Math.max(0, (el.clientWidth - width * k) / 2), y: 0 });
  }, [width, height]);

  // The wheel is the canvas's own (a passive listener could not stop the page scrolling).
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      if (e.ctrlKey || e.metaKey)
        zoom(Math.exp(-e.deltaY / 300), {
          x: e.clientX - r.left,
          y: e.clientY - r.top,
        });
      else setView((v) => ({ ...v, x: v.x - e.deltaX, y: v.y - e.deltaY }));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      el.removeEventListener("wheel", onWheel);
    };
  }, [zoom]);

  // A canvas wider than its frame opens fitted to the width, so nothing starts out of view; where that would make the
  // labels too small to read (a phone), it opens at the readable zoom on its anchor and pans.
  const fitted = useRef(false);
  useLayoutEffect(() => {
    const el = box.current;
    if (fitted.current || !width || !el) return;
    fitted.current = true;
    if (width <= el.clientWidth) return;
    if (el.clientWidth / width >= READABLE) fit();
    else setView({ k: READABLE, x: Math.min(0, Math.max(el.clientWidth - width * READABLE, el.clientWidth / 2 - anchor * READABLE)), y: 0 });
  }, [width, fit, anchor]);

  const distance = () => {
    const [a, b] = [...pointers.current.values()];
    return a && b ? Math.hypot(a.x - b.x, a.y - b.y) : null;
  };

  return (
    <div
      className={cn(
        "relative min-h-0 flex-1 overflow-clip bg-canvas",
        className,
      )}
    >
      <div
        ref={box}
        role="group"
        aria-label={`${label}. Zoom with plus and minus, fit with 0, pan with the arrows`}
        tabIndex={0}
        data-zoom={view.k.toFixed(2)}
        // A control reached by the keyboard is panned into view; the frame itself never scrolls.
        onFocusCapture={(e) => {
          const frame = e.currentTarget;
          frame.scrollLeft = 0;
          frame.scrollTop = 0;
          if (e.target === frame) return;
          const r = e.target.getBoundingClientRect();
          const b = frame.getBoundingClientRect();
          const margin = 24;
          const dx = r.left < b.left + margin ? b.left + margin - r.left : r.right > b.right - margin ? b.right - margin - r.right : 0;
          const dy = r.top < b.top + margin ? b.top + margin - r.top : r.bottom > b.bottom - margin ? b.bottom - margin - r.bottom : 0;
          if (dx || dy) setView((v) => ({ ...v, x: v.x + dx, y: v.y + dy }));
        }}
        onKeyDown={(e) => {
          if (e.target !== e.currentTarget) return;
          const pan = 48;
          const keys: Record<string, () => void> = {
            "+": () => {
              zoom(STEP);
            },
            "=": () => {
              zoom(STEP);
            },
            "-": () => {
              zoom(1 / STEP);
            },
            "0": fit,
            ArrowLeft: () => {
              setView((v) => ({ ...v, x: v.x + pan }));
            },
            ArrowRight: () => {
              setView((v) => ({ ...v, x: v.x - pan }));
            },
            ArrowUp: () => {
              setView((v) => ({ ...v, y: v.y + pan }));
            },
            ArrowDown: () => {
              setView((v) => ({ ...v, y: v.y - pan }));
            },
          };
          const act = keys[e.key];
          if (!act) return;
          e.preventDefault();
          act();
        }}
        onPointerDown={(e) => {
          // Controls keep their own presses; the background pans.
          if ((e.target as Element).closest("button, a, input")) return;
          pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
          e.currentTarget.setPointerCapture(e.pointerId);
          drag.current = { x: e.clientX, y: e.clientY, view, dist: distance() };
        }}
        onPointerMove={(e) => {
          if (!pointers.current.has(e.pointerId) || !drag.current) return;
          pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
          const start = drag.current;
          const dist = distance();
          if (dist !== null && start.dist !== null) {
            const r = e.currentTarget.getBoundingClientRect();
            const [a, b] = [...pointers.current.values()];
            const mid = {
              x: ((a?.x ?? 0) + (b?.x ?? 0)) / 2 - r.left,
              y: ((a?.y ?? 0) + (b?.y ?? 0)) / 2 - r.top,
            };
            const k = clamp(start.view.k * (dist / start.dist));
            setView({
              k,
              x: mid.x - ((mid.x - start.view.x) * k) / start.view.k,
              y: mid.y - ((mid.y - start.view.y) * k) / start.view.k,
            });
          } else
            setView({
              ...start.view,
              x: start.view.x + e.clientX - start.x,
              y: start.view.y + e.clientY - start.y,
            });
        }}
        onPointerUp={(e) => {
          pointers.current.delete(e.pointerId);
          drag.current = pointers.current.size
            ? {
                ...(drag.current ?? { x: 0, y: 0, dist: null }),
                view,
                dist: distance(),
              }
            : null;
        }}
        onPointerCancel={(e) => {
          pointers.current.delete(e.pointerId);
          drag.current = null;
        }}
        className="absolute inset-0 cursor-grab touch-none outline-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent active:cursor-grabbing"
      >
        <div
          className="absolute top-0 left-0 origin-top-left"
          style={{
            width,
            height,
            transform: `translate(${String(view.x)}px, ${String(view.y)}px) scale(${String(view.k)})`,
          }}
        >
          {children}
        </div>
      </div>
      {header ? (
        <div
          className="pointer-events-none absolute inset-x-0 top-0 z-(--z-labels) overflow-clip border-b border-border-subtle bg-canvas"
          style={{ height: header.height * view.k }}
          data-pinned-header
        >
          <div
            className="absolute top-0 left-0 origin-top-left"
            style={{ width, height: header.height, transform: `translate(${String(view.x)}px, 0) scale(${String(view.k)})` }}
          >
            {header.node}
          </div>
        </div>
      ) : null}
      <div
        role="toolbar"
        aria-label="Zoom"
        className="absolute right-3 bottom-3 z-(--z-labels) flex items-center gap-0.5 rounded-(--radius-md) border border-border bg-raised p-0.5 shadow-e2"
      >
        <IconButton
          label="Zoom out"
          shortcut="−"
          size="sm"
          disabled={view.k <= MIN + 0.001}
          onClick={() => {
            zoom(1 / STEP);
          }}
        >
          <Minus aria-hidden className="size-(--icon-sm)" />
        </IconButton>
        <span
          className="w-11 text-center type-label-12 tabular text-text-2"
          aria-live="polite"
        >
          {Math.round(view.k * 100)}%
        </span>
        <IconButton
          label="Zoom in"
          shortcut="+"
          size="sm"
          disabled={view.k >= MAX - 0.001}
          onClick={() => {
            zoom(STEP);
          }}
        >
          <Plus aria-hidden className="size-(--icon-sm)" />
        </IconButton>
        <IconButton label="Fit to screen" shortcut="0" size="sm" onClick={fit}>
          <Maximize aria-hidden className="size-(--icon-sm)" />
        </IconButton>
      </div>
    </div>
  );
}
