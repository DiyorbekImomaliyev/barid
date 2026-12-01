import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

/** What was checked, what was found, one action. */
export function EmptyState({
  icon: Icon,
  title,
  body,
  action,
  className,
  level = 2,
  alert = level === 1,
}: {
  icon: LucideIcon;
  title: string;
  body: string;
  action?: ReactNode;
  className?: string;
  /** 1 when the state replaces the whole page. */
  level?: 1 | 2;
  /** Announce it (error states). A page that simply has nothing to show yet passes false. */
  alert?: boolean;
}) {
  const Heading = level === 1 ? "h1" : "h2";
  return (
    <div className={cn("flex flex-col items-center justify-center gap-2 p-12 text-center", className)} role={alert ? "alert" : undefined}>
      <Icon aria-hidden className="mb-1 size-6 text-text-3" />
      <Heading className="type-heading-16 text-text">{title}</Heading>
      <p className="max-w-(--measure-narrow) type-copy-14 text-text-2">{body}</p>
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("skeleton h-2", className)} />;
}
