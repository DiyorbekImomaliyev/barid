import { ChevronRight, X } from "lucide-react";
import { Tabs } from "radix-ui";
import type { ReactNode } from "react";

import { setAsk, useAsk } from "@/components/ask-store";
import { IconButton } from "@/components/ui/icon-button";
import { InfoMark } from "@/components/ui/popover";
import { cn } from "@/lib/cn";

/**
 * The frame both sites' Explore share: a toolbar (the title, the 3D or Connections switch, where the selection is) and
 * the details dock (Details and Ask Barid), beside the view from 1280 px and over it, from the right, below that.
 */

/** Docked, the side panel names the place, so the crumbs show only undocked. */
export function ViewToolbar({
  crumbs,
  dockButton,
  switcher,
  about,
}: {
  crumbs: { label: string; onClick?: () => void }[] | null;
  dockButton?: ReactNode;
  switcher?: ReactNode;
  /** What the drawing is and is not, behind an info mark. */
  about: ReactNode;
}) {
  const list = crumbs ?? [];
  return (
    <div className="flex h-(--view-toolbar-h) shrink-0 items-center gap-3 border-b border-border-subtle bg-bg px-4 max-tablet:gap-2 max-tablet:px-2">
      <h1 className="type-heading-16 text-text max-tablet:sr-only">Explore</h1>
      {switcher}
      <InfoMark label="About this model">{about}</InfoMark>
      <nav aria-label="Selection" className="ml-auto flex min-w-0 items-center gap-1 type-copy-13 text-text-2">
        {list.map((c, i) => (
          // A phone keeps the last crumb only: the dock names the rest.
          <span key={c.label} className={cn("flex min-w-0 items-center gap-1", i < list.length - 1 && "max-tablet:hidden")}>
            {i > 0 ? <ChevronRight aria-hidden className="size-(--icon-sm) shrink-0 text-text-3" /> : null}
            {c.onClick && i < list.length - 1 ? (
              <button type="button" onClick={c.onClick} className="truncate rounded-(--radius-sm) hover:text-text hover:underline">
                {c.label}
              </button>
            ) : (
              <span className={cn("truncate", i === list.length - 1 && "text-text")}>{c.label}</span>
            )}
          </span>
        ))}
      </nav>
      {dockButton}
    </div>
  );
}

/** The dock: Details for the selection, Ask Barid for the site; the top bar's "Ask Barid" and this tab are one state. */
export function ExploreDock({ docked, open, onClose, details, agent }: { docked: boolean; open: boolean; onClose: () => void; details: ReactNode; agent: ReactNode }) {
  const tab = useAsk() ? "agent" : "inspector";
  return (
    <aside
      aria-label="Details"
      hidden={!docked && !open}
      className={cn(
        "flex w-(--dock-w) shrink-0 flex-col border-l border-border bg-surface",
        !docked && "absolute inset-y-0 right-0 z-(--z-dock) shadow-e3 max-tablet:w-full max-tablet:border-l-0",
      )}
    >
      <Tabs.Root
        value={tab}
        onValueChange={(v) => {
          setAsk(v === "agent");
        }}
        className="flex min-h-0 flex-1 flex-col"
      >
        <div className="flex h-(--dock-header-h) shrink-0 items-center border-b border-border-subtle px-4">
          <Tabs.List aria-label="Dock" className="inline-flex h-(--control-sm) items-center gap-0.5 rounded-(--radius-md) bg-overlay p-0.5">
            {[
              { v: "inspector", label: "Details" },
              { v: "agent", label: "Ask Barid" },
            ].map((t) => (
              <Tabs.Trigger
                key={t.v}
                value={t.v}
                className="inline-flex h-full items-center gap-1.5 rounded-(--radius-sm) px-3 type-label-13 text-text-2 hover:text-text data-[state=active]:bg-raised data-[state=active]:text-text data-[state=active]:shadow-e2"
              >
                {t.label}
              </Tabs.Trigger>
            ))}
          </Tabs.List>
          {!docked ? (
            <IconButton label="Close details" shortcut="Esc" size="sm" className="ml-auto" onClick={onClose}>
              <X className="size-(--icon)" />
            </IconButton>
          ) : null}
        </div>
        <Tabs.Content value="inspector" className="min-h-0 flex-1 overflow-y-auto">
          {details}
        </Tabs.Content>
        <Tabs.Content value="agent" className="min-h-0 flex-1">
          {agent}
        </Tabs.Content>
      </Tabs.Root>
    </aside>
  );
}
