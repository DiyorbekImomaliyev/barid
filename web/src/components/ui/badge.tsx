import type { ComponentProps } from "react";

import { cn } from "@/lib/cn";

const TONES = {
  neutral: "border-border bg-surface-2 text-fg-2",
  accent: "border-transparent bg-accent-soft text-accent-text",
  critical: "border-transparent bg-critical-soft text-critical-text",
  serious: "border-transparent bg-serious-soft text-serious-text",
  warning: "border-transparent bg-warning-soft text-warning-text",
  good: "border-transparent bg-good-soft text-good-text",
  info: "border-transparent bg-info-soft text-info-text",
  outline: "border-border bg-transparent text-fg-2",
} as const;

export type BadgeTone = keyof typeof TONES;

export interface BadgeProps extends ComponentProps<"span"> {
  tone?: BadgeTone;
}

export function Badge({ tone = "neutral", className, ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex h-5 shrink-0 items-center gap-1 rounded-sm border px-1.5 text-xs font-medium whitespace-nowrap",
        "[&_svg]:size-3 [&_svg]:shrink-0",
        TONES[tone],
        className,
      )}
      {...props}
    />
  );
}
