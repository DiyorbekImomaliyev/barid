import { ChevronDown, X } from "lucide-react";
import { Dialog, RadioGroup } from "radix-ui";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import type { Finding } from "@/data/model";
import { cn } from "@/lib/cn";

const REASONS = [
  // Four reasons and a note.
  { v: "expected", label: "Expected use", sub: "Staff or an event are using the rooms" },
  { v: "fixed", label: "Already fixed", sub: "Someone changed it outside Barid" },
  { v: "wrong", label: "Barid is wrong", sub: "The readings or the reasoning are wrong" },
  { v: "later", label: "Not now", sub: "Real, but it waits" },
] as const;

/** Dismiss asks for a reason, says how long, then confirms with a toast and Undo. */
export function DismissDialog({
  finding,
  open,
  onOpenChange,
  onConfirm,
}: {
  finding: Finding;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onConfirm: (reason: string, until: string) => void;
}) {
  const [reason, setReason] = useState<string>("expected");
  const [other, setOther] = useState("");
  const until = "the winter break ends";
  const label = REASONS.find((r) => r.v === reason)?.label ?? reason;
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-(--z-dialog) bg-(--scrim)" />
        <Dialog.Content className="fixed top-1/2 left-1/2 z-(--z-dialog) flex w-(--dialog-w) -translate-x-1/2 -translate-y-1/2 flex-col gap-4 rounded-(--radius-lg) border border-border bg-raised p-5 shadow-e3">
          <div className="pr-10">
            <Dialog.Title className="type-heading-16 text-text">Dismiss this finding</Dialog.Title>
            <Dialog.Description className="mt-1 type-copy-13 text-text-2">
              {finding.title}. The reason goes into the audit trail. Barid reopens the finding when the reason stops being true.
            </Dialog.Description>
          </div>
          <RadioGroup.Root value={reason} onValueChange={setReason} aria-label="Reason" className="flex flex-col gap-1">
            {REASONS.map((r) => (
              <label
                key={r.v}
                className={cn(
                  "flex cursor-default items-start gap-3 rounded-(--radius-md) border px-3 py-2",
                  reason === r.v ? "border-accent bg-accent-subtle" : "border-border hover:bg-hover",
                )}
              >
                <RadioGroup.Item
                  value={r.v}
                  className="mt-0.5 inline-flex size-4 shrink-0 items-center justify-center rounded-(--radius-full) border border-border-strong data-[state=checked]:border-accent"
                >
                  <RadioGroup.Indicator className="size-2 rounded-(--radius-full) bg-accent" />
                </RadioGroup.Item>
                <span className="flex flex-col">
                  <span className="type-label-13 text-text">{r.label}</span>
                  <span className="type-copy-12 text-text-2">{r.sub}</span>
                </span>
              </label>
            ))}
          </RadioGroup.Root>
          <label className="flex flex-col gap-1.5">
            <span className="type-label-13 text-text-2">
              Note <span className="text-text-3">{reason === "wrong" ? "(needed: say what is wrong)" : "(optional)"}</span>
            </span>
            <textarea
              rows={2}
              value={other}
              onChange={(e) => {
                setOther(e.target.value);
              }}
              className="resize-none rounded-(--radius-md) border border-border-strong bg-bg px-3 py-2 type-copy-13 text-text outline-none placeholder:text-text-3 focus:border-accent"
              placeholder={reason === "wrong" ? "For example, the room was booked through another system" : "For the audit trail"}
            />
          </label>
          <div className="flex items-center gap-2 type-copy-13 text-text-2">
            Valid until
            <button
              type="button"
              className="inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) border border-border px-2 type-label-13 text-text"
            >
              End of winter break
              <ChevronDown aria-hidden className="size-(--icon-sm) text-text-3" />
            </button>
          </div>
          <div className="flex justify-end gap-2">
            <Dialog.Close asChild>
              <Button variant="ghost">Cancel</Button>
            </Dialog.Close>
            <Button
              variant="primary"
              disabled={reason === "wrong" && !other.trim()}
              onClick={() => {
                onConfirm(other.trim() ? `${label}: ${other.trim()}` : label, until);
              }}
            >
              Dismiss finding
            </Button>
          </div>
          {/* Last in the tab order so focus starts on the reasons. */}
          <Dialog.Close asChild>
            <IconButton label="Close" size="sm" className="absolute top-4 right-4">
              <X className="size-(--icon)" />
            </IconButton>
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
