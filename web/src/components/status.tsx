import { CircleCheck, CircleDashed, CircleSlash, Diamond, TriangleAlert } from "lucide-react";

import type { Status } from "@/data/model";
import { STATUS_WORD } from "@/data/model";
import { cn } from "@/lib/cn";
import { FG, ON, SUBTLE } from "@/lib/status-classes";

const ICON = { fault: Diamond, waste: TriangleAlert, verify: CircleDashed, ok: CircleCheck, dismissed: CircleSlash } as const;

/** Shape + colour + (accessible) word: status is never colour alone. */
export function StatusIcon({ status, size = "md", className, onFill }: { status: Status; size?: "sm" | "md" | "lg"; className?: string; onFill?: boolean }) {
  const Icon = ICON[status];
  return (
    <Icon
      role="img"
      aria-label={STATUS_WORD[status]}
      className={cn(
        size === "sm" ? "size-(--icon-sm)" : size === "lg" ? "size-(--icon-lg)" : "size-(--icon)",
        onFill ? ON[status] : FG[status],
        "shrink-0",
        className,
      )}
      fill={status === "fault" ? "currentColor" : "none"}
      strokeWidth={status === "fault" ? 0 : undefined}
    />
  );
}

export function StatusPill({ status, label, className }: { status: Status; label?: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-(--radius-full) pr-2 pl-1.5 type-label-12 whitespace-nowrap",
        SUBTLE[status],
        FG[status],
        className,
      )}
    >
      <StatusIcon status={status} size="sm" />
      {label ?? STATUS_WORD[status]}
    </span>
  );
}

/** `decorative`: the number is drawn from CSS, so the parent's own name carries it and its visible text stays the label alone. */
export function CountBadge({
  count,
  tone = "accent",
  className,
  decorative = false,
}: {
  count: number;
  tone?: "accent" | "neutral";
  className?: string;
  decorative?: boolean;
}) {
  return (
    <span
      {...(decorative ? { "aria-hidden": true, "data-count": count } : {})}
      className={cn(
        decorative && "after:content-[attr(data-count)]",
        "inline-flex h-(--badge) min-w-(--badge) items-center justify-center rounded-(--radius-full) px-1 type-label-12 tabular",
        tone === "accent" ? "bg-accent-solid text-on-solid" : "bg-overlay text-text-2",
        className,
      )}
    >
      {decorative ? null : count}
    </span>
  );
}
