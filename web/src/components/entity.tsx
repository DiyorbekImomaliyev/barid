import { Link } from "react-router";

import { cn } from "@/lib/cn";
import { topologyHref } from "@/lib/links";

interface EntityProps {
  id: string;
  name?: string | null | undefined;
  label?: string | null | undefined;
  className?: string;
}

/** An entity by name, linking to it on the topology; the id is the accessible detail. */
export function EntityLink({ id, name, label, className }: EntityProps) {
  return (
    <Link
      to={topologyHref({ focus: id })}
      title={`${label ? `${label} ` : ""}${id}`}
      className={cn(
        "inline-flex max-w-full min-w-0 items-center gap-1.5 rounded-sm text-fg underline decoration-border-strong underline-offset-2 hover:decoration-accent",
        className,
      )}
    >
      {label ? <span className="shrink-0 font-mono text-[11px] text-fg-3 no-underline">{label}</span> : null}
      <span className="truncate">{name ?? id}</span>
    </Link>
  );
}

export function Mono({ children, className }: { children: React.ReactNode; className?: string }) {
  return <span className={cn("font-mono text-xs text-fg-2", className)}>{children}</span>;
}
