import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

import { Skeleton } from "./ui/states";

interface StatProps {
  label: ReactNode;
  value: ReactNode;
  unit?: ReactNode;
  detail?: ReactNode;
  /** Usually a <QueryInfo>, top right. */
  info?: ReactNode;
  loading?: boolean;
  tone?: "default" | "critical" | "good";
  className?: string;
}

/** One headline number with its unit and where it comes from. */
export function Stat({ label, value, unit, detail, info, loading = false, tone = "default", className }: StatProps) {
  return (
    <div className={cn("min-w-0 rounded-lg border border-border bg-surface p-4 shadow-sm", className)}>
      <div className="-mt-1 -mr-1.5 flex min-h-7 items-center justify-between gap-2">
        <span className="truncate text-xs font-medium text-fg-2">{label}</span>
        {info}
      </div>
      <div className="mt-1 flex items-baseline gap-1.5">
        {loading ? (
          <Skeleton className="my-1 h-6 w-20" />
        ) : (
          <span
            className={cn(
              "tabular text-2xl font-semibold tracking-tight-display",
              tone === "critical" && "text-critical-text",
              tone === "good" && "text-good-text",
            )}
          >
            {value}
          </span>
        )}
        {unit && !loading ? <span className="text-sm text-fg-3">{unit}</span> : null}
      </div>
      {detail ? <div className="mt-1 truncate text-xs text-fg-3">{detail}</div> : null}
    </div>
  );
}
