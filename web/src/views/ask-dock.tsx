import { X } from "lucide-react";
import { Suspense, useEffect, useState } from "react";
import { useLocation } from "react-router";

import { useFlags } from "@/app/flags";
import { setAsk, useAsk } from "@/components/ask-store";
import { ErrorBoundary } from "@/components/error-boundary";
import { IconButton } from "@/components/ui/icon-button";
import { Skeleton } from "@/components/ui/states";
import { useCampus } from "@/data/campus";
import { AgentPanel } from "@/views/agent-panel";

/** The recorded sessions the panel offers when no finding is in view: one per building, the flagship first. */
const QUESTIONS = ["J-3b8f8a29288e", "J-8eacf1ddd190", "J-7fb544a7b909"];

function AskBody() {
  const cs = useCampus();
  const flags = useFlags();
  const { pathname } = useLocation();
  const [picked, setPicked] = useState<string | null>(null);
  const hotel = pathname.startsWith("/tonight");
  // A finding's Review asks about that finding; elsewhere the panel opens on the questions Barid has answered.
  const reviewId = /^\/findings\/([^/]+)\/review/.exec(pathname)?.[1] ?? null;
  if (hotel) {
    return <AgentPanel cs={cs} finding={undefined} context="Hotel tower" note="The hotel is a sample: Barid has no recorded answers for it yet." />;
  }
  const id = reviewId ?? picked;
  const finding = id ? cs.findings.find((f) => f.id === id) : undefined;
  const suggestions = QUESTIONS.map((q) => cs.findings.find((f) => f.id === q))
    .filter((f) => f !== undefined)
    .map((f) => ({
      q: f.judgment.question,
      pick: () => {
        setPicked(f.id);
      },
    }));
  return (
    <AgentPanel
      cs={cs}
      finding={finding}
      state={flags.agent}
      suggestions={suggestions}
      onBack={
        reviewId
          ? undefined
          : () => {
              setPicked(null);
            }
      }
    />
  );
}

/**
 * The agent as the right dock on any page, opened from the top bar. Explore keeps its own dock,
 * where the same control selects the "Ask Barid" tab.
 */
export function AskDock() {
  const open = useAsk();
  const { pathname } = useLocation();
  const here = open && !pathname.startsWith("/explore");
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
    <aside aria-label="Ask Barid" className="flex w-(--dock-w) shrink-0 flex-col border-l border-border bg-surface">
      <div className="flex h-(--dock-header-h) shrink-0 items-center border-b border-border-subtle pr-2 pl-4">
        <h2 className="type-label-14 text-text">Questions</h2>
        <IconButton
          label="Close questions"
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
      <ErrorBoundary fallback={() => <p className="p-4 type-copy-13 text-text-2">Barid could not load the campus data.</p>}>
        <Suspense
          fallback={
            <div className="flex flex-col gap-3 p-4">
              <Skeleton className="w-2/3" />
              <Skeleton className="h-16 w-full" />
            </div>
          }
        >
          <div className="min-h-0 flex-1">
            <AskBody />
          </div>
        </Suspense>
      </ErrorBoundary>
    </aside>
  );
}
