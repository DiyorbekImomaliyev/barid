import { CircleAlert, HardDrive, RotateCcw } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { InfoMark } from "@/components/ui/popover";
import { toast } from "@/components/ui/toast-store";
import { COPY_LABEL, copyNote, openYourCopy, type CopyState } from "@/data/commands";
import { forgotten } from "@/data/decisions";
import { SITE } from "@/data/fields/bundle";
import { cn } from "@/lib/cn";

/** What "your copy" is, said once where the words first appear: the label's mark opens it. */
export const COPY_WORDS = "Your copy of the building graph, in this browser. Approving and dismissing change it only: Barid's committed record does not move.";

/**
 * "Your copy", said where decisions are made: two words, what they mean and where the copy is kept behind the mark,
 * and Reset, which returns it to Barid's data and forgets every decision made in this browser.
 */
export function CopyStrip({ copy, className }: { copy: CopyState; className?: string }) {
  const [resetting, setResetting] = useState(false);
  const reset = async () => {
    setResetting(true);
    try {
      // The copy this strip stands for: the hotel's on the hotel's screens.
      const site = copy.status?.dataset ?? SITE;
      await (await openYourCopy(site)).reset();
      forgotten(site);
      toast("Your copy is back to Barid's data. The decisions made here are gone.");
    } catch (error) {
      toast(`Reset failed: ${error instanceof Error ? error.message : String(error)}`);
    } finally {
      setResetting(false);
    }
  };
  return (
    <div data-copy className={cn("flex min-w-0 items-center gap-1.5 type-copy-12 text-text-2", className)}>
      <HardDrive aria-hidden className="size-(--icon-sm) shrink-0 text-text-3" />
      <span className="truncate" title={COPY_LABEL}>
        Your copy
      </span>
      <InfoMark label="What your copy is">
        <p className="type-copy-13 text-text">{COPY_WORDS}</p>
        {copy.status ? <p className="type-copy-12 text-text-2">{copyNote(copy.status)}</p> : null}
      </InfoMark>
      <Button
        variant="ghost"
        size="sm"
        disabled={copy.phase !== "open" || resetting}
        icon={<RotateCcw aria-hidden className="size-(--icon-sm)" />}
        onClick={() => {
          void reset();
        }}
      >
        Reset
      </Button>
    </div>
  );
}

/** Under the toolbar when the copy was made from an earlier version of Barid's data: say so, keep the decisions. */
export function OutdatedCopyBanner({ copy }: { copy: CopyState }) {
  if (!copy.status?.outdated) return null;
  return (
    <div role="alert" className="flex shrink-0 items-center gap-2 border-b border-border bg-raised px-4 py-2 type-copy-13 text-text">
      <CircleAlert aria-hidden className="size-(--icon) text-text-2" />
      {copyNote(copy.status)}
    </div>
  );
}
