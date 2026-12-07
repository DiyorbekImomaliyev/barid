import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { useLocation, useNavigate } from "react-router";

import { choosePath, endTour, goStep, useTourState, type TourPath } from "@/components/tour-store";
import { SITE } from "@/data/fields/bundle";
import { readItems, runningNew } from "@/data/fields/today";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";
import { cn } from "@/lib/cn";
import { tokenNumber } from "@/lib/tokens";

type Place = "right" | "bottom-end" | "top-end" | "inside-bottom-end" | "inside-top-end";

interface Step {
  /** The route the step stands on (path and query); the "why" path's is the card it chose. */
  route: string;
  /** Selector of the control the step rings; the first match. */
  anchor: string;
  /** Selector of the region the card sits on, when it is not the ringed control. */
  at?: string;
  /** No ring: the step stands on a region, not on a control. */
  bare?: boolean;
  title: string;
  body: string;
  place: Place;
}

const mark = (name: string) => `[data-tour="${name}"]`;

/** The three ways in, each a short path on the screen it lands on. Titles of five words or fewer, one short sentence each. */
function pathSteps(path: Exclude<TourPath, "start">, hotel: boolean, review: string | null): Step[] {
  const q = hotel ? "?site=hotel" : "";
  if (path === "saving") return [{ route: `/savings${q}`, anchor: "[data-headline]", title: "A saving, measured", body: "Metered after the fix, against a baseline model.", place: "bottom-end" }];
  if (path === "record") return [{ route: `/audit${q}`, anchor: mark("verify"), title: "Check the record yourself", body: "Verify recomputes every hash of the chain, here.", place: "bottom-end" }];
  const route = review ?? (hotel ? "/tonight" : "/today");
  const why = "Each step is a hop in the graph, from the plant to the rooms.";
  return [
    hotel
      ? { route, anchor: mark("play"), title: "Why Barid thinks so", body: why, place: "bottom-end" }
      : // Over the model's empty upper half, never over the step list it describes.
        { route, anchor: mark("play"), at: mark("why-model"), title: "Why Barid thinks so", body: why, place: "inside-top-end" },
    { route, anchor: mark("approve"), title: "Approving is safe to try", body: "The site is simulated; Undo works until it applies.", place: "top-end" },
  ];
}

/** The start, on the site's home: over the top right of the screen, ringing nothing. */
const startStep = (hotel: boolean): Step => ({ route: hotel ? "/tonight" : "/today", anchor: "#main", bare: true, title: "Where to start", body: "", place: "inside-top-end" });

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

/** Where the anchor is now; polled while the tour is open, so layout changes, scrolling and late renders are followed. */
function useAnchor(selector: string | null): Box | null {
  const [box, setBox] = useState<Box | null>(null);
  useEffect(() => {
    if (!selector) return;
    const read = () => {
      const el = document.querySelector(selector);
      const r = el?.getBoundingClientRect();
      const next = r && r.width > 0 ? { top: r.top, left: r.left, width: r.width, height: r.height } : null;
      setBox((prev) => (same(prev, next) ? prev : next));
    };
    read();
    const id = window.setInterval(read, 150);
    window.addEventListener("resize", read);
    return () => {
      window.clearInterval(id);
      window.removeEventListener("resize", read);
    };
  }, [selector]);
  return selector ? box : null;
}

const CHOICE =
  "flex h-(--control) w-full items-center rounded-(--radius-md) bg-on-solid/10 px-3 text-left type-label-13 hover:bg-on-solid/20 focus-visible:outline-on-solid";

/**
 * The coach mark. Non-modal: the page behind stays usable. It opens on the home with three ways in, then points at the
 * real control of the chosen path and rings it, takes focus on each step, returns it at the end, and ends for good on
 * Dismiss, Esc or Done.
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
  const atBox = useAnchor(here && s.at ? s.at : null);
  const cardBox = s?.at ? atBox : box;
  const card = useRef<HTMLDivElement>(null);
  const next = useRef<HTMLButtonElement>(null);
  const before = useRef<Element | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const titleId = useId();
  const bodyId = useId();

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
  }, [path, step, box, cardBox, size.w, size.h]);

  // Focus moves to the first action once per step, when the card is placed and visible (a hidden card cannot take focus).
  const ready = box !== null && cardBox !== null && size.w > 0;
  useEffect(() => {
    if (ready) (card.current?.querySelector<HTMLButtonElement>("[data-first]") ?? next.current)?.focus({ preventScroll: true });
  }, [path, step, ready]);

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

  if (!s || step === null || !box || !cardBox) return null;

  const gap = tokenNumber("space-unit") * 3;
  const pad = tokenNumber("space-unit") * 4;
  let top: number;
  let left: number;
  let arrow: "left" | "top" | "bottom" | null = null;
  // On a narrow screen there is no room beside the control: the card goes below it instead of over it.
  const beside = box.left + box.width + gap + size.w + pad <= window.innerWidth;
  if (s.place === "right" && !beside) {
    top = box.top + box.height + gap;
    left = box.left + box.width - size.w;
    arrow = "top";
  } else if (s.place === "right") {
    top = box.top;
    left = box.left + box.width + gap;
    arrow = "left";
  } else if (s.place === "bottom-end") {
    top = box.top + box.height + gap;
    left = box.left + box.width - size.w;
    arrow = "top";
  } else if (s.place === "top-end") {
    top = box.top - gap - size.h;
    left = box.left + box.width - size.w;
    arrow = "bottom";
  } else if (s.place === "inside-top-end") {
    // Inside the region, top right: the model's empty upper half beside the ringed control, or the home's corner.
    top = cardBox.top + pad;
    left = cardBox.left + cardBox.width - pad - size.w;
    arrow = s.bare ? null : "top";
  } else {
    // Inside the model, bottom right: over the plain east wing, clear of the amber rooms, the legend and the camera bar.
    top = cardBox.top + cardBox.height - pad - size.h;
    left = cardBox.left + cardBox.width - pad - size.w;
  }
  top = Math.max(pad, Math.min(window.innerHeight - size.h - pad, top));
  left = Math.max(pad, Math.min(window.innerWidth - size.w - pad, left));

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
  const ring = s.place === "inside-bottom-end" ? 0 : tokenNumber("space-unit");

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
      <div
        ref={card}
        data-tour-card={path}
        role="dialog"
        aria-modal="false"
        aria-labelledby={titleId}
        aria-describedby={s.body ? bodyId : undefined}
        onKeyDown={onKeyDown}
        className="fixed z-(--z-popover) flex w-(--pop-w) flex-col gap-2 rounded-(--radius-md) bg-accent-solid p-4 text-on-solid shadow-e3"
        style={{ top, left, visibility: size.w ? "visible" : "hidden" }}
      >
        {arrow ? (
          <span
            aria-hidden
            className={cn(
              "absolute size-3 rotate-45 bg-accent-solid",
              arrow === "left" && "top-5 -left-1.5",
              arrow === "top" && "-top-1.5 right-6",
              arrow === "bottom" && "right-6 -bottom-1.5",
            )}
          />
        ) : null}
        <h2 id={titleId} className="type-heading-16">
          {s.title}
        </h2>
        {s.body ? (
          <p id={bodyId} className="type-copy-14">
            {s.body}
          </p>
        ) : null}
        {path === "start" ? (
          <>
            <ul aria-label="Ways in" className="flex flex-col gap-1.5">
              {(
                [
                  ["why", hotel ? "See why a room is too humid" : "See why a room is cold"],
                  ["saving", "See the measured saving"],
                  ["record", "Check the record"],
                ] as const
              ).map(([p, label], i) => (
                <li key={p}>
                  <button
                    type="button"
                    data-first={i === 0 ? "" : undefined}
                    onClick={() => {
                      choose(p);
                    }}
                    className={CHOICE}
                  >
                    {label}
                  </button>
                </li>
              ))}
            </ul>
            <div className="mt-1 flex justify-end">
              <button type="button" onClick={endTour} className="h-(--control-sm) rounded-(--radius-md) px-2.5 type-label-13 hover:bg-on-solid/15">
                Dismiss
              </button>
            </div>
          </>
        ) : (
          <div className="mt-2 flex items-center gap-1">
            {steps.length > 1 ? (
              <span className="mr-auto type-label-13 tabular" aria-label={`Step ${String(step + 1)} of ${String(steps.length)}`}>
                {step + 1}/{steps.length}
              </span>
            ) : (
              <span className="mr-auto" />
            )}
            <button type="button" onClick={endTour} className="h-(--control-sm) rounded-(--radius-md) px-2.5 type-label-13 hover:bg-on-solid/15">
              Dismiss
            </button>
            {step > 0 ? (
              <button
                type="button"
                onClick={() => {
                  go(step - 1);
                }}
                className="h-(--control-sm) rounded-(--radius-md) px-2.5 type-label-13 hover:bg-on-solid/15"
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
        )}
      </div>
    </>
  );
}
