import { Check, ChevronRight, Clock, EyeOff } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { StatusIcon } from "@/components/status";
import { ValueFigure } from "@/components/value";
import type { RegisterRow } from "@/data/register";
import { cn } from "@/lib/cn";

/** One figure with its frame and basis, the same function as the cards and Review. */
export function RegisterMoney({ row }: { row: RegisterRow }) {
  return <ValueFigure m={row.money} id={row.finding.id} size="sm" className="justify-end text-right" />;
}

/**
 * A register row inside Today's "All": where it stands, the title, one figure and a date.
 * `detail` adds a second line (a dismissed finding's reason); `end` replaces the chevron (Reopen).
 */
export function RegisterRowItem({
  row,
  detail,
  end,
  first,
  from = "all",
}: {
  row: RegisterRow;
  detail?: ReactNode;
  end?: ReactNode;
  first: boolean;
  /** Where the record's back link returns: Today's "All" or Savings. */
  from?: "all" | "savings";
}) {
  const f = row.finding;
  const icon =
    row.standing === "open" ? (
      <StatusIcon status={f.status} />
    ) : row.standing === "approved" ? (
      <Clock aria-hidden className="size-(--icon) shrink-0 text-text-2" />
    ) : row.standing === "fixed" ? (
      <Check aria-hidden className="size-(--icon) shrink-0 text-text-3" />
    ) : (
      <EyeOff aria-hidden className="size-(--icon) shrink-0 text-text-3" />
    );
  return (
    // A long title wraps instead of being cut; the row grows from its usual height.
    <li className={cn("flex min-h-(--row-inbox) items-center gap-3 px-4 py-2 hover:bg-hover", !first && "border-t border-border-subtle")}>
      {icon}
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <Link
          to={`/findings/${f.id}/review?from=${from}`}
          className={cn("type-copy-14 text-pretty hover:underline", row.standing === "open" ? "text-text" : "text-text-2 hover:text-text")}
        >
          {f.title}
        </Link>
        {detail}
      </div>
      <RegisterMoney row={row} />
      <span className="w-28 text-right type-copy-12 whitespace-nowrap text-text-2 tabular">{row.dateText}</span>
      {end ?? <ChevronRight aria-hidden className="size-(--icon) shrink-0 text-text-3" />}
    </li>
  );
}
