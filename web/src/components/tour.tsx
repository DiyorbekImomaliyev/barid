import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router";

import { choosePath, endTour, goStep, useTourState, type TourPath } from "@/components/tour-store";
import { Button } from "@/components/ui/button";
import { SITE } from "@/data/fields/bundle";
import { readItems, runningNew } from "@/data/fields/today";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";
import { cn } from "@/lib/cn";
import { tokenNumber } from "@/lib/tokens";

interface Step {
  /** The route the step stands on (path and query); the "why" path's is the card it chose. */
  route: string;
  /** Selector of the control the step rings; the first match. */
  anchor: string;
  /** No ring: the step stands on a region, not on a control. */
  bare?: boolean;
  /**
   * The place in the page's own flow the card goes, when the screen has one (`TourSlot`): beside what it describes,
   * never over the 3D view, the path, the title or an answer. A step without one floats below its control.
   */
  slot?: TourSlotName;
  title: string;
  body: string;
}

/** The screens' places for the tour's cards: the home's top, above the path, above Approve. */
export type TourSlotName = "start" | "why" | "approve";

const mark = (name: string) => `[data-tour="${name}"]`;
const slotOf = (name: TourSlotName) => `[data-tour-slot="${name}"]`;

/** The three ways in, each a short path on the screen it lands on. Titles of five words or fewer, one short sentence each. */
function pathSteps(path: Exclude<TourPath, "start">, hotel: boolean, review: string | null): Step[] {
  const q = hotel ? "?site=hotel" : "";
  if (path === "saving") return [{ route: `/savings${q}`, anchor: "[data-headline]", title: "A saving, measured", body: "Metered after the fix, against a baseline model." }];
  if (path === "record") return [{ route: `/audit${q}`, anchor: mark("verify"), title: "Check the record yourself", body: "Verify recomputes every hash of the chain, here." }];
  const route = review ?? (hotel ? "/tonight" : "/today");
  return [
    { route, anchor: mark("play"), slot: "why", title: "Why Barid thinks so", body: "Each step is a hop in the graph, from the plant to the rooms." },
    { route, anchor: mark("approve"), slot: "approve", title: "Approving is safe to try", body: "The site is simulated; Undo works until it applies." },
  ];
}

/** The start, on the site's home, at the top of the page under its title, ringing nothing. */
const startStep = (hotel: boolean): Step => ({ route: hotel ? "/tonight" : "/today", anchor: "#main", bare: true, slot: "start", title: "Where to start", body: "" });

/** The card "see why" opens on each site: a cold classroom, a humid guest room; else the first that needs you. */
const WHY_RULE: Readonly<Record<string, RegExp>> = { [SITE]: /too_cold|overcooled/, [HOTEL_SITE]: /humidity/ };

function whyRoute(site: string): string | null {
  const items = (readItems(site) ?? []).filter((i) => runningNew(i.card));
  const item = items.find((i) => WHY_RULE[site]?.test(i.card.finding.rule ?? "")) ?? items[0];
  return item ? `/findings/${encodeURIComponent(item.card.id)}/review?why=1${site === HOTEL_SITE ? "&site=hotel" : ""}` : null;
}

/** "/audit?site=hotel" stands on "/audit" with `site=hotel` in the query; a step's own query must hold. */
function onRoute(route: string, pathname: string, search: string): boolean {
  const [path, query = ""] = route.split("?");
  if (path !== pathname) return false;
  const here = new URLSearchParams(search);
  return [...new URLSearchParams(query)].every(([k, v]) => k === "why" || here.get(k) === v);
}

interface Box {
  top: number;
  left: number;
  width: number;
  height: number;
}

const same = (a: Box | null, b: Box | null) =>
  a === b ||
  (a !== null &&
    b !== null &&
    Math.abs(a.top - b.top) < 0.5 &&
    Math.abs(a.left - b.left) < 0.5 &&
    Math.abs(a.width - b.width) < 0.5 &&
    Math.abs(a.height - b.height) < 0.5);

/**
 * Polls the page while the tour is open, so layout changes, scrolling and late renders are followed. A value read for
 * another selector is never returned: on a new step, nothing is placed until its own control and place are found.
 */
function usePoll<T>(selector: string | null, read: (el: Element | null) => T, equal: (a: T, b: T) => boolean, none: T): T {
  const [found, setFound] = useState<{ selector: string | null; value: T }>({ selector: null, value: none });
  const readRef = useRef(read);
  const equalRef = useRef(equal);
  useLayoutEffect(() => {
    readRef.current = read;
    equalRef.current = equal;
  });
  useEffect(() => {
    if (!selector) return;
    const tick = () => {
      const next = readRef.current(document.querySelector(selector));
      setFound((prev) => (prev.selector === selector && equalRef.current(prev.value, next) ? prev : { selector, value: next }));
    };
    tick();
    const id = window.setInterval(tick, 150);
    window.addEventListener("resize", tick);
    return () => {
      window.clearInterval(id);
      window.removeEventListener("resize", tick);
    };
  }, [selector]);
  return selector && found.selector === selector ? found.value : none;
}

/** Where the anchor is now. */
function useAnchor(selector: string | null): Box | null {
  return usePoll<Box | null>(
    selector,
    (el) => {
      const r = el?.getBoundingClientRect();
      return r && r.width > 0 ? { top: r.top, left: r.left, width: r.width, height: r.height } : null;
    },
    same,
    null,
  );
}

/** The screen's place for the card, once it is on the page. */
function useSlot(selector: string | null): Element | null {
  return usePoll<Element | null>(selector, (el) => el, (a, b) => a === b, null);
}

/** A screen's place for a tour card, in its own flow: empty and taking no room until a step stands there. */
export function TourSlot({ name, className }: { name: TourSlotName; className?: string }) {
  return <div data-tour-slot={name} className={cn("empty:hidden", className)} />;
}

const QUIET = "h-(--control-sm) rounded-(--radius-md) px-2.5 type-label-13 hover:bg-on-solid/15";

/**
 * The coach mark. Non-modal: the page behind stays usable. It opens on the home with three ways in, then points at the
 * real control of the chosen path and rings it, takes focus on each step, returns it at the end, and ends for good on
 * Dismiss, Esc or Done. Where the screen gives it a place (`TourSlot`) the card sits in the page's flow beside what it
 * describes; elsewhere it floats below the control it rings.
 */
export function Tour() {
  const { path, step, route } = useTourState();
  const { pathname, search } = useLocation();
  const navigate = useNavigate();
  const hotel = useSite() === "hotel";
  const steps = path === "start" ? [startStep(hotel)] : pathSteps(path, hotel, route);
  const s = step === null ? null : (steps[step] ?? null);
  const here = s !== null && onRoute(s.route, pathname, search);
  const box = useAnchor(here ? s.anchor : null);
  const slot = useSlot(here && s.slot ? slotOf(s.slot) : null);
  const card = useRef<HTMLDivElement>(null);
  const next = useRef<HTMLButtonElement>(null);
  const before = useRef<Element | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const titleId = useId();
  const bodyId = useId();
  const inline = slot !== null;

  // Remember where focus was when the tour opened; give it back when it ends.
  const open = step !== null;
  useEffect(() => {
    if (!open) return;
    before.current = document.activeElement;
    return () => {
      const el = before.current;
      if (el instanceof HTMLElement && document.contains(el)) el.focus({ preventScroll: true });
    };
  }, [open]);

  useLayoutEffect(() => {
    const el = card.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (Math.abs(r.width - size.w) > 0.5 || Math.abs(r.height - size.h) > 0.5) setSize({ w: r.width, h: r.height });
  }, [path, step, box, slot, size.w, size.h]);

  // Focus moves to the first action once per step, when the card is placed and visible (a hidden card cannot take focus).
  // A card in the page's flow is brought into view first: on a phone, Approve's place is below the fold.
  const ready = box !== null && size.w > 0 && (!s?.slot || inline);
  useEffect(() => {
    if (!ready) return;
    if (inline) card.current?.scrollIntoView({ block: "nearest" });
    (card.current?.querySelector<HTMLButtonElement>("[data-first]") ?? next.current)?.focus({ preventScroll: true });
  }, [path, step, ready, inline]);

  useEffect(() => {
    if (!open) return;
    // Esc closes only the top layer: with a popover or menu open, that layer takes the Esc and the tour stays.
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const layer = document.querySelector('[role="dialog"][data-state="open"]:not([data-tour-card]), [role="menu"][data-state="open"], [role="alertdialog"]');
      if (layer) return;
      endTour();
    };
    // Capture phase on window runs before the layer's own Esc handler (Radix listens on the document), so the open layer is still in the DOM.
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
    };
  }, [open]);

  // A step with a place on its screen waits for it; it never floats over the page instead.
  if (!s || step === null || !box || (s.slot && !slot)) return null;

  const go = (n: number) => {
    if (n < 0) return;
    if (n >= steps.length) {
      endTour();
      return;
    }
    const target = steps[n];
    goStep(n);
    if (target && !onRoute(target.route, pathname, search)) void navigate(target.route);
  };
  /** A way in: its first step's screen, in the state the step describes. */
  const choose = (p: Exclude<TourPath, "start">) => {
    const review = p === "why" ? whyRoute(hotel ? HOTEL_SITE : SITE) : null;
    choosePath(p, review);
    const first = pathSteps(p, hotel, review)[0];
    if (first) void navigate(first.route);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (path === "start") return;
    if (e.key === "ArrowRight") go(step + 1);
    else if (e.key === "ArrowLeft") go(step - 1);
    else return;
    e.preventDefault();
  };
  const last = step === steps.length - 1;
  const ring = tokenNumber("space-unit");
  const ways = [
    ["why", hotel ? "See why a room is too humid" : "See why a room is cold"],
    ["saving", "See the measured saving"],
    ["record", "Check the record"],
  ] as const;

  const title = (
    <h2 id={titleId} className={inline ? "type-label-14 whitespace-nowrap text-text" : "type-heading-16"}>
      {s.title}
    </h2>
  );
  const body = s.body ? (
    <p id={bodyId} className={inline ? "type-copy-13 text-text-2" : "type-copy-14"}>
      {s.body}
    </p>
  ) : null;
  const counter =
    steps.length > 1 ? (
      <span className="type-label-13 tabular" aria-label={`Step ${String(step + 1)} of ${String(steps.length)}`}>
        {step + 1}/{steps.length}
      </span>
    ) : null;

  let content: ReactNode;
  if (path === "start" && inline) {
    content = (
      <>
        {title}
        <ul aria-label="Ways in" className="flex flex-wrap items-center gap-2">
          {ways.map(([p, label], i) => (
            <li key={p}>
              <Button
                size="sm"
                variant="secondary"
                data-first={i === 0 ? "" : undefined}
                onClick={() => {
                  choose(p);
                }}
              >
                {label}
              </Button>
            </li>
          ))}
        </ul>
        <Button size="sm" variant="ghost" className="ml-auto" onClick={endTour}>
          Dismiss
        </Button>
      </>
    );
  } else if (inline) {
    content = (
      <>
        <div className="flex min-w-0 flex-1 basis-60 flex-col gap-0.5">
          {title}
          {body}
        </div>
        <div className="ml-auto flex items-center gap-1 text-text-2">
          {counter}
          <Button size="sm" variant="ghost" className="ml-1" onClick={endTour}>
            Dismiss
          </Button>
          {step > 0 ? (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                go(step - 1);
              }}
            >
              Back
            </Button>
          ) : null}
          <Button
            data-first=""
            size="sm"
            variant="primary"
            onClick={() => {
              go(step + 1);
            }}
          >
            {last ? "Done" : "Next"}
          </Button>
        </div>
      </>
    );
  } else {
    content = (
      <>
        <span aria-hidden className="absolute -top-1.5 right-6 size-3 rotate-45 bg-accent-solid" />
        {title}
        {body}
        <div className="mt-2 flex items-center gap-1">
          <span className="mr-auto">{counter}</span>
          <button type="button" onClick={endTour} className={QUIET}>
            Dismiss
          </button>
          {step > 0 ? (
            <button
              type="button"
              onClick={() => {
                go(step - 1);
              }}
              className={QUIET}
            >
              Back
            </button>
          ) : null}
          <button
            ref={next}
            type="button"
            onClick={() => {
              go(step + 1);
            }}
            className="h-(--control-sm) rounded-(--radius-md) bg-on-solid px-3 type-label-13 text-accent-solid hover:bg-on-solid/90 focus-visible:outline-on-solid"
          >
            {last ? "Done" : "Next"}
          </button>
        </div>
      </>
    );
  }

  // Below the control, its right edge on the control's, inside the screen.
  const gap = tokenNumber("space-unit") * 3;
  const pad = tokenNumber("space-unit") * 4;
  const top = Math.max(pad, Math.min(window.innerHeight - size.h - pad, box.top + box.height + gap));
  const left = Math.max(pad, Math.min(window.innerWidth - size.w - pad, box.left + box.width - size.w));

  const shell = (
    <div
      ref={card}
      data-tour-card={path}
      data-tour-inline={inline || undefined}
      role={inline ? "region" : "dialog"}
      aria-modal={inline ? undefined : "false"}
      aria-labelledby={titleId}
      aria-describedby={s.body ? bodyId : undefined}
      onKeyDown={onKeyDown}
      className={
        inline
          ? "flex flex-wrap items-center gap-x-4 gap-y-2 rounded-(--radius-md) border border-accent bg-accent-subtle px-4 py-2.5"
          : "fixed z-(--z-popover) flex w-(--pop-w) flex-col gap-2 rounded-(--radius-md) bg-accent-solid p-4 text-on-solid shadow-e3"
      }
      style={inline ? undefined : { top, left, visibility: size.w ? "visible" : "hidden" }}
    >
      {content}
    </div>
  );

  return (
    <>
      {/* The ring around the real control; it never blocks the page. */}
      {s.bare ? null : (
        <div
          aria-hidden
          className="pointer-events-none fixed z-(--z-popover) rounded-(--radius-md) outline-2 outline-offset-2 outline-accent motion-safe:transition-[top,left,width,height] motion-safe:duration-(--dur-3)"
          style={{ top: box.top - ring, left: box.left - ring, width: box.width + ring * 2, height: box.height + ring * 2 }}
        />
      )}
      {slot ? createPortal(shell, slot) : shell}
    </>
  );
}
