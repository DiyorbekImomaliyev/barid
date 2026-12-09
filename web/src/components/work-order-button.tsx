import { Download } from "lucide-react";
import { useState } from "react";

import { saveWorkOrder } from "@/components/decide";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import type { TodayItem } from "@/data/fields/today";

const LABEL = "Download work order";

/**
 * Saves an approved card's work order as a Markdown file. `event` is the ledger event of the card's approval when the
 * screen already holds it (Audit); otherwise it is read from the copy. The look: a button (Review's footer), the icon
 * alone (a list row), or a quiet line of text (an Audit row, beside "Show record").
 */
export function WorkOrderButton({
  item,
  site,
  event,
  look = "button",
}: {
  item: TodayItem;
  site: string;
  event?: { id: string; hash: string };
  look?: "button" | "icon" | "text";
}) {
  const [busy, setBusy] = useState(false);
  const decision = item.card.decision;
  const save = () => {
    setBusy(true);
    void saveWorkOrder(item, site, event && decision ? { approval: decision, event } : undefined).finally(() => {
      setBusy(false);
    });
  };
  const icon = <Download aria-hidden className="size-(--icon-sm)" />;
  if (look === "icon")
    return (
      <IconButton label={LABEL} size="sm" disabled={busy} onClick={save}>
        {icon}
      </IconButton>
    );
  if (look === "text")
    return (
      <button
        type="button"
        disabled={busy}
        onClick={save}
        className="-mx-1 inline-flex h-6 items-center gap-1 rounded-(--radius-sm) px-1 type-copy-12 text-text-2 hover:bg-hover hover:text-text disabled:text-text-disabled"
      >
        {icon}
        {LABEL}
      </button>
    );
  return (
    <Button variant="secondary" icon={icon} disabled={busy} onClick={save}>
      {LABEL}
    </Button>
  );
}
