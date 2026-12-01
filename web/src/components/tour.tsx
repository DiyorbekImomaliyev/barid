import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { useLocation, useNavigate } from "react-router";

import { endTour, goStep, useTourState } from "@/components/tour-store";
import { cn } from "@/lib/cn";
import { tokenNumber } from "@/lib/tokens";

type Place = "right" | "bottom-end" | "top-end" | "inside-bottom-end" | "inside-top-end";

interface Step {
  route: string;
  /** `data-tour` value of the control the step rings. */
  anchor: string;
  /** `data-tour` value of the region the card sits on, when it is not the ringed control. */
  at?: string;
  title: string;
  body: string;
  place: Place;
}

/** The classroom card on the visitor's copy: the standby on first-floor Lecture Hall room groups. */
const CLASSROOMS = `/findings/${encodeURIComponent("C-zone_overcooled_unscheduled:LH-L1-Z4:20251221T0700")}/review`;

/** Four steps, a first-time reader's first minute. Titles of five words or fewer, one sentence of fifteen or fewer. */
const STEPS: Step[] = [
  {
    route: "/today",
    anchor: "needs",
    title: "Decide what needs you",
    body: "Each card is cooling spent on empty rooms. Review opens its fix.",
    place: "right",
  },
  {
    route: "/explore",
    anchor: "twin",
    title: "See where it happens",
    body: "Amber rooms are cooled while empty. Click one for its details.",
    place: "inside-bottom-end",
  },
  {
    route: CLASSROOMS,
    anchor: "play",
    // Over the model's empty upper half, never over the step list it describes.
    at: "why-model",
    title: "Watch why Barid thinks so",
    body: "Press Show why to walk from the cooling plant to the empty rooms.",
    place: "inside-top-end",
  },
  {
    route: CLASSROOMS,
    anchor: "approve",
    title: "Approving is safe to try",
    body: "Press Approve: the campus is simulated, and Undo works until it applies.",
    place: "top-end",
  },
];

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
function useAnchor(name: string | null): Box | null {
  const [box, setBox] = useState<Box | null>(null);
  useEffect(() => {
    if (!name) return;
    const read = () => {
      const el = document.querySelector(`[data-tour="${name}"]`);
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
  }, [name]);
  return name ? box : null;
}

/**
 * The coach mark. Non-modal: the page behind stays usable. It points at the real control and rings it,
 * takes focus on each step, returns it at the end, and ends for good on Dismiss, Esc or Done.
 */
export function Tour() {
  const { step } = useTourState();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const s = step === null ? null : (STEPS[step] ?? null);
  const here = s !== null && pathname === s.route;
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
  }, [step, box, cardBox, size.w, size.h]);

  // Focus moves to Next once per step, when the card is placed and visible (a hidden card cannot take focus).
  const ready = box !== null && cardBox !== null && size.w > 0;
  useEffect(() => {
    if (ready) next.current?.focus({ preventScroll: true });
  }, [step, ready]);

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
    // Inside the region, top right: the model's empty upper half, beside the ringed control.
    top = cardBox.top + pad;
    left = cardBox.left + cardBox.width - pad - size.w;
    arrow = "top";
  } else {
    // Inside the model, bottom right: over the plain east wing, clear of the amber rooms, the legend and the camera bar.
    top = cardBox.top + cardBox.height - pad - size.h;
    left = cardBox.left + cardBox.width - pad - size.w;
  }
  top = Math.max(pad, Math.min(window.innerHeight - size.h - pad, top));
  left = Math.max(pad, Math.min(window.innerWidth - size.w - pad, left));

  const go = (n: number) => {
    if (n < 0) return;
    if (n >= STEPS.length) {
      endTour();
      return;
    }
    const target = STEPS[n];
    goStep(n);
    if (target && target.route !== pathname) void navigate(target.route);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "ArrowRight") go(step + 1);
    else if (e.key === "ArrowLeft") go(step - 1);
    else return;
    e.preventDefault();
  };
  const last = step === STEPS.length - 1;
  const ring = s.place === "inside-bottom-end" ? 0 : tokenNumber("space-unit");

  return (
    <>
      {/* The ring around the real control; it never blocks the page. */}
      <div
        aria-hidden
        className="pointer-events-none fixed z-(--z-popover) rounded-(--radius-md) outline-2 outline-offset-2 outline-accent motion-safe:transition-[top,left,width,height] motion-safe:duration-(--dur-3)"
        style={{ top: box.top - ring, left: box.left - ring, width: box.width + ring * 2, height: box.height + ring * 2 }}
      />
      <div
        ref={card}
        data-tour-card=""
        role="dialog"
        aria-modal="false"
        aria-labelledby={titleId}
        aria-describedby={bodyId}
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
        <p id={bodyId} className="type-copy-14">
          {s.body}
        </p>
        <div className="mt-2 flex items-center gap-1">
          <span className="mr-auto type-label-13 tabular" aria-label={`Step ${String(step + 1)} of ${String(STEPS.length)}`}>
            {step + 1}/{STEPS.length}
          </span>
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
      </div>
    </>
  );
}
