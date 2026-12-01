import { BellOff, CalendarClock, MessagesSquare } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { MemoryActions } from "@/components/decide";
import { Button } from "@/components/ui/button";
import type { CardNote, InboxCard } from "@/data/contract";
import { roleName, useAudit, type AuditRow } from "@/data/fields/audit";
import { commandKindOf, storeTime } from "@/data/fields/today";
import { dayYear, isoDay, time } from "@/lib/format";

/**
 * What the product remembers about a card, in one place for Today and Review: a note says who, when, why and until
 * when; a quiet card says so and can be reopened; two notes that disagree can be settled; a note due for review asks
 * "Still true?". A person never sees a note's id.
 */

export type Memory = { kind: "quiet"; note: CardNote } | { kind: "conflict"; notes: CardNote[] } | { kind: "due"; notes: CardNote[] };

/** The notes still in force, oldest first. */
const inForce = (card: InboxCard): CardNote[] => card.notes.filter((n) => n.closed_reason === null);

/** Which memory state a card is in, or null: a conflict first, then a review that is due, then a note keeping it quiet. */
export function memoryOf(card: InboxCard): Memory | null {
  const notes = inForce(card);
  if (card.flags.conflict && notes.length > 1) return { kind: "conflict", notes };
  if (card.flags.review_due && notes.length) {
    const asked = notes.filter((n) => n.review_at !== null);
    return { kind: "due", notes: asked.length ? asked : notes };
  }
  if (card.state === "suppressed") {
    const note = notes.find((n) => n.id === card.flags.suppressed_by) ?? notes.at(-1);
    if (note) return { kind: "quiet", note };
  }
  return null;
}

const KIND_WORD: Readonly<Record<CardNote["kind"], string>> = { expected: "Expected", false_alarm: "False alarm", confirm: "Real fault", note: "Note" };

/** When a note ends: its end, or the day it asks again. */
export function untilOf(note: CardNote): string | null {
  const end = storeTime(note.valid_to);
  if (end) return `Until ${dayYear(end)}`;
  return note.review_at ? `Review on ${dayYear(isoDay(note.review_at.slice(0, 10)))}` : null;
}

/** One note: its kind, who, when, why in its own words, and until when (or the review day). */
export function MemoryNote({ note }: { note: CardNote }) {
  const when = storeTime(note.recorded_at);
  const until = untilOf(note);
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <p className="type-copy-12 text-text-2">
        <span className="type-label-12 text-text">{KIND_WORD[note.kind]}</span> · {roleName(note.by_role)}
        {when ? (
          <>
            {" "}
            · <span className="tabular">{dayYear(when)}</span>
          </>
        ) : null}
      </p>
      <p className="type-copy-13 text-pretty text-text">“{note.text}”</p>
      {until ? <p className="type-copy-12 tabular text-text-2">{until}</p> : null}
    </div>
  );
}

function Frame({ icon, title, children, label }: { icon: ReactNode; title: string; children: ReactNode; label: string }) {
  return (
    <section aria-label={label} data-memory className="flex flex-col gap-2 rounded-(--radius-md) border border-border-subtle bg-overlay px-3 py-2.5">
      <h4 className="flex items-center gap-1.5 type-label-13 text-text">
        {icon}
        {title}
      </h4>
      {children}
    </section>
  );
}

const ICON = "size-(--icon-sm) text-text-2";

/** The card's memory, or nothing: kept quiet (Reopen), two notes (keep one), or a review due (Still true?). */
export function MemoryPanel({ card, act }: { card: InboxCard; act: MemoryActions }) {
  const [busy, setBusy] = useState(false);
  const memory = memoryOf(card);
  if (!memory) return null;
  const run = (work: () => Promise<unknown>) => () => {
    if (busy) return;
    setBusy(true);
    void work().finally(() => {
      setBusy(false);
    });
  };

  if (memory.kind === "quiet")
    return (
      <Frame icon={<BellOff aria-hidden className={ICON} />} title="Kept quiet" label="Kept quiet by a note">
        <div className="flex items-start justify-between gap-3">
          <MemoryNote note={memory.note} />
          <Button size="sm" disabled={busy} onClick={run(() => act.reopen(memory.note))}>
            Reopen
          </Button>
        </div>
      </Frame>
    );

  if (memory.kind === "conflict")
    return (
      <Frame icon={<MessagesSquare aria-hidden className={ICON} />} title="Two notes disagree" label="Two notes disagree">
        <ul className="flex flex-col gap-2">
          {memory.notes.map((note) => (
            <li key={note.id} className="flex items-start justify-between gap-3">
              <MemoryNote note={note} />
              <Button
                size="sm"
                disabled={busy}
                aria-label={`Keep the note by ${roleName(note.by_role)}`}
                onClick={run(() =>
                  act.keep(
                    memory.notes.filter((n) => n.id !== note.id),
                  ),
                )}
              >
                Keep
              </Button>
            </li>
          ))}
        </ul>
        <p className="type-copy-12 text-text-2">Keep one. The other is retracted.</p>
      </Frame>
    );

  return (
    <Frame icon={<CalendarClock aria-hidden className={ICON} />} title="Still true?" label="Review due">
      <ul className="flex flex-col gap-2">
        {memory.notes.map((note) => (
          <li key={note.id} className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
            <MemoryNote note={note} />
            <span className="flex items-center gap-1.5">
              {commandKindOf(note) ? (
                <Button size="sm" disabled={busy} onClick={run(() => act.renew(note))}>
                  Yes, keep quiet
                </Button>
              ) : null}
              <Button size="sm" variant="ghost" disabled={busy} onClick={run(() => act.reopen(note))}>
                No, reopen
              </Button>
            </span>
          </li>
        ))}
      </ul>
    </Frame>
  );
}

// --- A decision and what superseded it ------------------------------------------------------------------------------

export interface HistoryRow {
  key: string;
  verb: "Approved" | "Withdrawn";
  by: string;
  at: Date | null;
  reason: string | null;
}

/** Approvals and withdrawals on one card, oldest first, from Audit's rows. */
export function historyOf(rows: readonly AuditRow[], card: string): HistoryRow[] {
  return rows
    .filter((r: AuditRow) => r.card?.id === card && (r.verb === "approved" || r.verb === "withdrawn"))
    .sort((a, b) => a.seq - b.seq)
    .map((r) => ({ key: r.event.id, verb: r.verb === "approved" ? "Approved" : "Withdrawn", by: r.by, at: r.at, reason: r.verb === "withdrawn" ? r.reason : null }));
}

/** The short history of a decision: who, when and (for a withdrawal) why. */
export function DecisionHistory({ rows }: { rows: readonly HistoryRow[] }) {
  if (!rows.length) return null;
  return (
    <ol aria-label="History" className="flex flex-col gap-0.5">
      {rows.map((r) => (
        <li key={r.key} className="type-copy-12 text-text-2">
          <span className="type-label-12 text-text">{r.verb}</span> · {r.by}
          {r.at ? (
            <>
              {" "}
              · <span className="tabular">{`${dayYear(r.at)}, ${time(r.at)}`}</span>
            </>
          ) : null}
          {r.reason ? <> · “{r.reason}”</> : null}
        </li>
      ))}
    </ol>
  );
}

/** A withdrawn card's history, read from Audit's rows on the copy: the same two rows Audit lists. */
export function CardHistory({ card }: { card: InboxCard }) {
  const audit = useAudit();
  return audit.phase === "ready" ? <DecisionHistory rows={historyOf(audit.value.rows, card.id)} /> : null;
}
