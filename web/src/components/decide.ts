import { toast } from "@/components/ui/toast-store";
import type { ApplyResult } from "@/data/commands";
import type { InboxCard, ReasonCode } from "@/data/contract";
import { SITE } from "@/data/fields/bundle";
import { decideOn, noteOf, type ExpectFields } from "@/data/fields/today";

/** Words for a command that did not apply: the copy's own reason. */
const refusedText = (what: string, result: ApplyResult) => (result.status === "refused" ? `Not ${what}: ${result.reason}` : "");

/** Approve on the copy; the toast names the work order and offers Undo (a withdrawal). */
export async function approveCard(card: InboxCard, site: string = SITE): Promise<ApplyResult> {
  const result = await decideOn(site).approve(card.id);
  if (result.status === "refused") toast(refusedText("approved", result));
  else
    toast(`Approved. Work order ${card.work_order} is open for the site team.`, () => {
      void withdrawCard(card, site);
    });
  return result;
}

/** Undo an approval: a withdrawal supersedes it and keeps it on record. */
export async function withdrawCard(card: InboxCard, site: string = SITE): Promise<ApplyResult> {
  const result = await decideOn(site).withdraw(card.id);
  toast(result.status === "refused" ? refusedText("undone", result) : "Approval withdrawn and kept on record. Nothing changed in the building.");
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
    toast(`Note added about ${card.where[fields.scope] ?? fields.scope}. Barid asks again on ${fields.review_at ?? ""}.`, () => {
      void decideOn(site).retract(note).then((undone) => {
        toast(undone.status === "refused" ? refusedText("retracted", undone) : "Note retracted.");
      });
    });
  return result;
}
