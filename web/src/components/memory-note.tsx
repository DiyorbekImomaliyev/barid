import { BellOff, CalendarClock, MessagesSquare, Undo2 } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { MemoryActions } from "@/components/decide";
import { WhyQuiet } from "@/components/memory-trail";
import { Button } from "@/components/ui/button";
import type { CardNote, InboxCard } from "@/data/contract";
import { roleName, useAudit } from "@/data/fields/audit";
import { approvalUndone, historyOf, memoryOf, untilOf, type HistoryRow } from "@/data/fields/memory";
import { commandKindOf, storeTime } from "@/data/fields/today";
import { dayYear, time } from "@/lib/format";

/**
 * What the product remembers about a card, in one place for Today and Review: a note says who, when, why and until
 * when; a quiet card says so and can be reopened; two notes that disagree can be settled; a note due for review asks
 * "Still true?". A person never sees a note's id.
 */

const KIND_WORD: Readonly<Record<CardNote["kind"], string>> = { expected: "Expected", false_alarm: "False alarm", confirm: "Real fault", note: "Note" };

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

/**
 * The card's memory, or nothing: kept quiet (Reopen), two notes (keep one), a review due (Still true?), or an approval
 * that was withdrawn, so the card needs a decision again (its history).
 */
export function MemoryPanel({ card, act }: { card: InboxCard; act: MemoryActions }) {
  const [busy, setBusy] = useState(false);
  const memory = memoryOf(card);
  if (!memory)
    return approvalUndone(card) ? (
      <Frame icon={<Undo2 aria-hidden className={ICON} />} title="Approval withdrawn" label="Approval withdrawn">
        <CardHistory card={card} />
      </Frame>
    ) : null;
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
          <div className="flex min-w-0 flex-col gap-1">
            <MemoryNote note={memory.note} />
            <WhyQuiet site={act.site} card={card} />
          </div>
          <span className="flex shrink-0 items-center gap-1.5">
            <Button size="sm" variant="ghost" disabled={busy} aria-label="Say this is a real fault" onClick={run(() => act.confirm(memory.note))}>
              Real fault
            </Button>
            <Button size="sm" disabled={busy} onClick={run(() => act.reopen(memory.note))}>
              Reopen
            </Button>
          </span>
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

/** A card's approvals and withdrawals, read from Audit's rows on the copy: the same rows Audit lists. */
export function CardHistory({ card }: { card: InboxCard }) {
  const audit = useAudit();
  return audit.phase === "ready" ? <DecisionHistory rows={historyOf(audit.value.rows, card.id)} /> : null;
}
