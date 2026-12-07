import { X } from "lucide-react";
import { lazy, Suspense, useEffect } from "react";
import { useLocation } from "react-router";

import { setAsk, useAsk } from "@/components/ask-store";
import { ErrorBoundary } from "@/components/error-boundary";
import { IconButton } from "@/components/ui/icon-button";
import { Skeleton } from "@/components/ui/states";
import { SITE } from "@/data/fields/bundle";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";

/** The panel's code (search, the recorded answers' replay, the graph around a node) loads when the dock first opens. */
const AskPanel = lazy(async () => ({ default: (await import("@/views/agent-panel")).AskPanel }));

/**
 * The agent as the right dock on any page, opened from the top bar. Explore keeps its own dock,
 * where the same control selects the "Ask Barid" tab.
 */
export function AskDock() {
  const open = useAsk();
  const { pathname } = useLocation();
  const hotel = useSite() === "hotel" || pathname.startsWith("/tonight");
  const here = open && !pathname.startsWith("/explore");
  // On a finding's Review, the panel opens on that card, read from its own site's copy.
  const review = /^\/findings\/([^/]+)\/review/.exec(pathname)?.[1];
  const card = review ? decodeURIComponent(review) : null;
  useEffect(() => {
    if (!here) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // Esc closes the top layer only: an open popover, menu, dialog or the tour goes first.
      if (document.querySelector('[role="dialog"][data-state="open"], [role="menu"][data-state="open"], [role="alertdialog"], [data-tour-card]')) return;
      setAsk(false);
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [here]);
  if (!here) return null;
  return (
    // Beside the page from 1280 px; over it, from the right, below that; the whole width on a phone.
    <aside
      aria-label="Ask Barid"
      className="flex w-(--dock-w) shrink-0 flex-col border-l border-border bg-surface max-desktop:absolute max-desktop:inset-y-0 max-desktop:right-0 max-desktop:z-(--z-dock) max-desktop:shadow-e3 max-tablet:w-full max-tablet:border-l-0"
    >
      <div className="flex h-(--dock-header-h) shrink-0 items-center border-b border-border-subtle pr-2 pl-4">
        <h2 className="type-label-14 text-text">Ask Barid</h2>
        <span className="ml-2 type-copy-12 text-text-2">{hotel ? "Hotel" : "Campus"}</span>
        <IconButton
          label="Close Ask Barid"
          shortcut="Esc"
          size="sm"
          className="ml-auto"
          onClick={() => {
            setAsk(false);
          }}
        >
          <X className="size-(--icon)" />
        </IconButton>
      </div>
      <ErrorBoundary fallback={(error) => <p className="p-4 type-copy-13 text-text-2">{error.message}</p>}>
        <Suspense
          fallback={
            <div className="flex flex-col gap-3 p-4">
              <Skeleton className="w-2/3" />
              <Skeleton className="h-16 w-full" />
            </div>
          }
        >
          <div className="min-h-0 flex-1">
            <AskPanel site={hotel ? HOTEL_SITE : SITE} card={card} />
          </div>
        </Suspense>
      </ErrorBoundary>
    </aside>
  );
}
