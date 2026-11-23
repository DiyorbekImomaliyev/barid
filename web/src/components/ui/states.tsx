import { CircleAlert, LoaderCircle, RotateCcw } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/cn";

import { Button } from "./button";

export function Skeleton({ className, ...props }: ComponentProps<"div">) {
  return <div aria-hidden className={cn("animate-pulse rounded-sm bg-surface-3", className)} {...props} />;
}

interface StateProps {
  icon?: ReactNode;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}

/** Nothing to show, and why: an empty result is information, not a failure. */
export function EmptyState({ icon, title, children, action, className }: StateProps) {
  return (
    <div className={cn("flex flex-col items-center justify-center gap-2 px-6 py-10 text-center", className)}>
      {icon ? (
        <div className="mb-1 flex size-9 items-center justify-center rounded-md border border-border bg-surface-2 text-fg-3 [&_svg]:size-4">
          {icon}
        </div>
      ) : null}
      <p className="text-sm font-medium text-fg">{title}</p>
      {children ? <div className="max-w-md text-sm text-fg-3">{children}</div> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

interface ErrorStateProps extends Omit<StateProps, "icon"> {
  error?: Error | string | null | undefined;
  onRetry?: () => void;
}

export function ErrorState({ title, error, children, onRetry, className }: ErrorStateProps) {
  const message = typeof error === "string" ? error : error?.message;
  return (
    <div role="alert" className={cn("flex flex-col items-center justify-center gap-2 px-6 py-10 text-center", className)}>
      <div className="mb-1 flex size-9 items-center justify-center rounded-md bg-critical-soft text-critical-text [&_svg]:size-4">
        <CircleAlert />
      </div>
      <p className="text-sm font-medium text-fg">{title}</p>
      {message ? <p className="max-w-lg font-mono text-xs break-words text-fg-2">{message}</p> : null}
      {children ? <div className="max-w-md text-sm text-fg-3">{children}</div> : null}
      {onRetry ? (
        <Button size="sm" className="mt-2" onClick={onRetry}>
          <RotateCcw />
          Try again
        </Button>
      ) : null}
    </div>
  );
}

export function LoadingState({ label = "Loading", className }: { label?: string; className?: string }) {
  return (
    <div role="status" className={cn("flex items-center justify-center gap-2 px-6 py-10 text-sm text-fg-3", className)}>
      <LoaderCircle className="size-4 animate-spin" aria-hidden />
      {label}
    </div>
  );
}
