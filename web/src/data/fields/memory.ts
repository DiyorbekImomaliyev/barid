import type { CardNote, InboxCard } from "@/data/contract";
import type { AuditRow } from "@/data/fields/audit";
import { storeTime } from "@/data/fields/today";
import { dayYear, isoDay } from "@/lib/format";

/** What the product remembers about a card, as the screens draw it. */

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

/** The card's approval was withdrawn: it is open again, with the withdrawal as the decision in force. */
export const approvalUndone = (card: InboxCard): boolean => (card.state === "new" || card.state === "suppressed") && card.decision?.kind === "withdraw";

/** When a note ends: its end, or the day it asks again. */
export function untilOf(note: CardNote): string | null {
  const end = storeTime(note.valid_to);
  if (end) return `Until ${dayYear(end)}`;
  return note.review_at ? `Review on ${dayYear(isoDay(note.review_at.slice(0, 10)))}` : null;
}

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

