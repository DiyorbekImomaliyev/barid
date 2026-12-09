import { toast } from "@/components/ui/toast-store";
import type { Approval } from "@/components/work-order";
import type { ApplyResult } from "@/data/commands";
import type { CardNote, InboxCard, ReasonCode } from "@/data/contract";
import { SITE } from "@/data/fields/bundle";
import { commandKindOf, decideOn, noteOf, sayAgain, type ExpectFields, type TodayItem } from "@/data/fields/today";
import { dayYear, isoDay } from "@/lib/format";
import { workOrderOf } from "@/data/contract";

/** An approval just made, with the ledger event it appended (null on a replay this copy has no event for). */
export interface FreshApproval {
  approval: Approval;
  event: { id: string; hash: string } | null;
}

/** Words for a command that did not apply: the copy's own reason. */
const refusedText = (what: string, result: ApplyResult) => (result.status === "refused" ? `Not ${what}: ${result.reason}` : "");

/** Save an approved card's work order as a Markdown file; the code that writes it loads on first use. */
export async function saveWorkOrder(item: TodayItem, site: string, fresh?: FreshApproval): Promise<void> {
  const { downloadWorkOrder } = await import("@/components/work-order");
  await downloadWorkOrder(item, site, fresh);
}

/**
 * Approve on the copy, with the reason the decision records; the toast names the work order, offers its file and Undo.
 * The file is written from this approval and the ledger event it appended.
 */
export async function approveCard(item: TodayItem, site: string = SITE, reason?: string): Promise<ApplyResult> {
  const { card } = item;
  const result = await decideOn(site).approve(card.id, reason);
  if (result.status === "refused") {
    toast(refusedText("approved", result));
    return result;
  }
  const { command, event } = result;
  const fresh: FreshApproval = {
    approval: { id: typeof result.row.decision === "string" ? result.row.decision : `D-${command.id}`, at: command.at, role: command.role, reason: reason ?? null },
    event: event ? { id: event.id, hash: event.hash } : null,
  };
  toast(
    `Approved. Work order ${workOrderOf(card)} is open for the site team.`,
    () => {
      void withdrawCard(card, site);
    },
    {
      label: "Download work order",
      run: () => {
        void saveWorkOrder(item, site, fresh);
      },
    },
  );
  return result;
}

/** Undo an approval: a withdrawal supersedes it, keeps it on record and puts the card back in Needs you. */
export async function withdrawCard(card: InboxCard, site: string = SITE): Promise<ApplyResult> {
  const result = await decideOn(site).withdraw(card.id);
  toast(result.status === "refused" ? refusedText("undone", result) : "Approval withdrawn and kept on record. The card needs you again.");
  return result;
}

/** Dismiss on the copy; a dismissal is final, so the toast has no Undo. */
export async function dismissCard(card: InboxCard, code: ReasonCode, note: string, label: string, site: string = SITE): Promise<ApplyResult> {
  const result = await decideOn(site).dismiss(card.id, code, note);
  if (result.status !== "refused") toast(`Dismissed: ${label}. Saved in your copy's ledger.`);
  return result;
}

/** The expected-use note, with Undo (a retraction). */
export async function expectCard(card: InboxCard, fields: ExpectFields, site: string = SITE): Promise<ApplyResult> {
  const result = await decideOn(site).expect(card.id, fields);
  const note = noteOf(result);
  if (note)
    toast(`Note added.${fields.review_at ? ` Barid asks again on ${dayYear(isoDay(fields.review_at.slice(0, 10)))}.` : ""}`, () => {
      void decideOn(site).retract(note).then((undone) => {
        toast(undone.status === "refused" ? refusedText("retracted", undone) : "Note retracted.");
      });
    });
  return result;
}

// --- Memory: a note kept, reopened or asked about again -------------------------------------------------------------

/** What a person can do with the notes on a card; each is commands on the copy. */
export interface MemoryActions {
  /** The site whose copy the card and its notes are on. */
  site: string;
  /** Retract the note that keeps the card quiet (or answers "Still true?" with no); Undo says it again. */
  reopen: (note: CardNote) => Promise<ApplyResult>;
  /** Keep one of two notes: the others are retracted; Undo says them again. */
  keep: (others: readonly CardNote[]) => Promise<ApplyResult | null>;
  /** The quiet note is wrong: say it is a real fault. The same role's note is replaced; another role's stays, and the two disagree. */
  confirm: (note: CardNote) => Promise<ApplyResult>;
  /** "Still true?" yes: the note is said again, asking again in 30 days. Null where no command writes that kind of note. */
  renew: (note: CardNote) => Promise<ApplyResult | null>;
}

/** Say a retracted note again, as the same kind; undefined when no command writes that kind. */
function restore(card: InboxCard, notes: readonly CardNote[], site: string): (() => void) | undefined {
  const again = notes.flatMap((note) => {
    const kind = commandKindOf(note);
    return kind ? [{ kind, fields: sayAgain(card, note) }] : [];
  });
  if (again.length !== notes.length) return undefined;
  return () => {
    void Promise.all(again.map(({ kind, fields }) => decideOn(site).say(card.id, kind, fields))).then((done) => {
      const refused = done.find((r) => r.status === "refused");
      toast(refused ? refusedText("restored", refused) : "Note restored.");
    });
  };
}

export function memoryActions(card: InboxCard, site: string = SITE): MemoryActions {
  return {
    site,
    reopen: async (note) => {
      const result = await decideOn(site).retract(note.id, "Reopened in Barid.");
      toast(result.status === "refused" ? refusedText("reopened", result) : "Reopened. It is back in Needs you.", result.status === "refused" ? undefined : restore(card, [note], site));
      return result;
    },
    keep: async (others) => {
      let last: ApplyResult | null = null;
      for (const other of others) {
        last = await decideOn(site).retract(other.id, "The other note was kept in Barid.");
        if (last.status === "refused") break;
      }
      if (last?.status === "refused") toast(refusedText("kept", last));
      else toast("Note kept. The other is retracted.", restore(card, others, site));
      return last;
    },
    confirm: async (note) => {
      const result = await decideOn(site).say(card.id, "confirm", sayAgain(card, { ...note, text: "This is a real fault." }, new Date()));
      if (result.status === "refused") {
        toast(refusedText("noted", result));
        return result;
      }
      const made = noteOf(result);
      // A note of another role stays in force, so this one can be taken back; the same role's was replaced.
      const undo =
        made && result.command.role !== note.by_role
          ? () => {
              void decideOn(site).retract(made).then((undone) => {
                toast(undone.status === "refused" ? refusedText("retracted", undone) : "Note retracted.");
              });
            }
          : undefined;
      toast("Noted: a real fault. It is back in Needs you.", undo);
      return result;
    },
    renew: async (note) => {
      const kind = commandKindOf(note);
      if (!kind) return null;
      const result = await decideOn(site).say(card.id, kind, sayAgain(card, note, new Date()));
      toast(result.status === "refused" ? refusedText("kept", result) : "Kept. Barid asks again in 30 days.");
      return result;
    },
  };
}
