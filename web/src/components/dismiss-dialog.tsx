import { X } from "lucide-react";
import { Dialog, RadioGroup } from "radix-ui";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import type { ApplyResult } from "@/data/commands";
import type { InboxCard, ReasonCode } from "@/data/contract";
import { expectFrom, REASONS, type ExpectFields } from "@/data/fields/today";
import { cn } from "@/lib/cn";
import { dayYear, isoDay } from "@/lib/format";

const SCOPE_WORD = { unit: "unit", zone: "room group", building: "building", site: "site" } as const;

type Step = { at: "reason" } | { at: "note"; fields: ExpectFields };

const FIELD =
  "resize-none rounded-(--radius-md) border border-border-strong bg-bg px-3 py-2 type-copy-13 text-text outline-none placeholder:text-text-3 focus:border-accent";

/**
 * Dismiss asks for a reason from the pick-list and an optional note (needed for "Barid is wrong"), and says that a
 * dismissal is final. Dismissing as expected use then offers the note that keeps the next card like it quiet: about
 * the narrowest place the card names, for its rule only, asking "still true?" in 30 days.
 */
export function DismissDialog({
  card,
  open,
  onOpenChange,
  onDismiss,
  onExpect,
}: {
  card: InboxCard;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Applies the dismissal; a refusal stays in the dialog with its reason. */
  onDismiss: (code: ReasonCode, note: string) => Promise<ApplyResult>;
  onExpect: (fields: ExpectFields) => Promise<ApplyResult>;
}) {
  const [code, setCode] = useState<ReasonCode>("expected_use");
  const [note, setNote] = useState("");
  const [step, setStep] = useState<Step>({ at: "reason" });
  const [refused, setRefused] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const needsNote = code === "wrong" && !note.trim();

  const dismiss = async () => {
    setBusy(true);
    setRefused(null);
    try {
      const result = await onDismiss(code, note.trim());
      if (result.status === "refused") {
        setRefused(result.reason);
        setStep({ at: "reason" });
      } else if (code === "expected_use") {
        setStep({ at: "note", fields: expectFrom(card, { at: result.command.at, reason: note.trim() || undefined }) });
      } else {
        onOpenChange(false);
      }
    } catch (error) {
      setRefused(error instanceof Error ? error.message : String(error));
      setStep({ at: "reason" });
    } finally {
      setBusy(false);
    }
  };

  const expect = async (fields: ExpectFields) => {
    setBusy(true);
    setRefused(null);
    try {
      const result = await onExpect(fields);
      if (result.status === "refused") {
        setRefused(result.reason);
        setStep({ at: "note", fields });
        return;
      }
      onOpenChange(false);
    } catch (error) {
      setRefused(error instanceof Error ? error.message : String(error));
      setStep({ at: "note", fields });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-(--z-dialog) bg-(--scrim)" />
        <Dialog.Content className="fixed top-1/2 left-1/2 z-(--z-dialog) flex w-(--dialog-w) max-w-[calc(100vw-32px)] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 rounded-(--radius-lg) border border-border bg-raised p-5 shadow-e3">
          {step.at === "note" ? (
            <>
              <div className="pr-10">
                <Dialog.Title className="type-heading-16 text-text">Expect this use?</Dialog.Title>
                <Dialog.Description className="mt-1 type-copy-13 text-text-2">
                  Dismissed. A note keeps the next finding like it quiet, and asks you again on {dayYear(isoDay(step.fields.review_at ?? ""))}.
                </Dialog.Description>
              </div>
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 type-copy-13">
                <dt className="text-text-2">About</dt>
                <dd className="text-text">
                  The {SCOPE_WORD[step.fields.scope]} <span className="type-mono-12">{card.where[step.fields.scope]}</span>
                </dd>
                <dt className="text-text-2">Only for</dt>
                {/* The rule in words, as the card names it; its id stays in the note the command writes. */}
                <dd className="text-text" data-only-for="">
                  {step.fields.rule_ids?.length
                    ? step.fields.rule_ids.map((r) => (r === card.finding.rule ? (card.finding.rule_title ?? "this rule") : "another rule")).join(", ")
                    : "every rule"}
                </dd>
                <dt className="text-text-2">Still true?</dt>
                <dd className="text-text tabular">{dayYear(isoDay(step.fields.review_at ?? ""))}</dd>
              </dl>
              <label className="flex flex-col gap-1.5">
                <span className="type-label-13 text-text-2">Note</span>
                <textarea
                  rows={2}
                  value={step.fields.reason}
                  onChange={(e) => {
                    setStep({ at: "note", fields: { ...step.fields, reason: e.target.value } });
                  }}
                  className={FIELD}
                />
              </label>
              {refused ? (
                <p role="alert" className="type-copy-13 text-text">
                  Not added: {refused}
                </p>
              ) : null}
              <div className="flex justify-end gap-2">
                <Dialog.Close asChild>
                  <Button variant="ghost">Skip</Button>
                </Dialog.Close>
                <Button
                  variant="primary"
                  disabled={busy || !step.fields.reason.trim()}
                  onClick={() => {
                    void expect({ ...step.fields, reason: step.fields.reason.trim() });
                  }}
                >
                  Add the note
                </Button>
              </div>
            </>
          ) : (
            <>
              <div className="pr-10">
                <Dialog.Title className="type-heading-16 text-text">Dismiss this finding</Dialog.Title>
                <Dialog.Description className="mt-1 type-copy-13 text-text-2">
                  {card.title}. The reason goes into the ledger. A dismissal is final: there is no undo.
                </Dialog.Description>
              </div>
              <RadioGroup.Root
                value={code}
                onValueChange={(v) => {
                  setCode(v as ReasonCode);
                }}
                aria-label="Reason"
                className="flex flex-col gap-1"
              >
                {REASONS.map((r) => (
                  <label
                    key={r.code}
                    className={cn(
                      "flex cursor-default items-start gap-3 rounded-(--radius-md) border px-3 py-2",
                      code === r.code ? "border-accent bg-accent-subtle" : "border-border hover:bg-hover",
                    )}
                  >
                    <RadioGroup.Item
                      value={r.code}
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
                  Note <span className="text-text-3">{code === "wrong" ? "(needed: say what is wrong)" : "(optional)"}</span>
                </span>
                <textarea
                  rows={2}
                  value={note}
                  onChange={(e) => {
                    setNote(e.target.value);
                  }}
                  className={FIELD}
                  placeholder={code === "wrong" ? "For example, the room was booked through another system" : "For the ledger"}
                />
              </label>
              {refused ? (
                <p role="alert" className="type-copy-13 text-text">
                  Not dismissed: {refused}
                </p>
              ) : null}
              <div className="flex justify-end gap-2">
                <Dialog.Close asChild>
                  <Button variant="ghost">Cancel</Button>
                </Dialog.Close>
                <Button
                  variant="primary"
                  disabled={busy || needsNote}
                  onClick={() => {
                    void dismiss();
                  }}
                >
                  Dismiss finding
                </Button>
              </div>
            </>
          )}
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
