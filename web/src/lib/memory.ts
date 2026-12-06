/**
 * Memory's verdict on the open cards, decided from the notes in force and recorded on the copy: a port of
 * `barid.agent.memory` (`assess`, `in_force`, `refresh`), which `barid inbox` runs inside the inbox build. The copy has
 * no inbox build, so `applyCommand` runs `refresh` after each command that writes or closes a note, at the instant the
 * command is recorded at. It reads with the catalogue's `agent_feedback_in_force` and writes with `card_memory`, the
 * statements Python uses, and writes only where the verdict differs from the one the card carries.
 *
 * Times go to the statements as text (`2026-12-03T09:00:00+03:00`): Relate's WASM build takes JSON parameters only,
 * where Python passes date-times. That is the one conversion at the edge: `agent_feedback_in_force` turns the text into
 * a date-time once, at its top (`datetime($at)`), so its comparisons against the notes' `valid_*` and `recorded_at`
 * read typed values either way and the rows are the same as Python's; `card_memory` stores `datetime($at)`.
 */
import { run, type Database } from "@/relate/loader";
import type { Params, Row } from "@/relate/types";

/** Kinds of note that say a card needs no action. */
export const SUPPRESSING_KINDS: readonly string[] = ["expected", "false_alarm"];

/** More card-note pairs in force than this at once means notes are misscoped; memory stops. */
const MAX_ROWS = 10_000;

const OPEN_CARDS = `
MATCH (c:InboxItem)
WHERE c.state IN ['new', 'suppressed']
RETURN c.id AS card,
       EXISTS { MATCH (c)-[:RAISED_FOR|COVERS]->(:Finding)-[:DETECTED_BY]->(s:Rule) WHERE s.safety_floor = true } AS safety_floor,
       c.suppressed_by AS suppressed_by, c.rank_lowered_by AS rank_lowered_by,
       coalesce(c.conflict, false) AS conflict, coalesce(c.review_due, false) AS review_due,
       coalesce(c.note_ids, []) AS note_ids
ORDER BY card
LIMIT $limit
`;

/** One note in force on one card, as `agent_feedback_in_force` returns it. */
export interface Note {
  card: string;
  safetyFloor: boolean;
  id: string;
  kind: string;
  byRole: string;
  recordedAt: string;
  reviewDue: boolean;
}

/** Memory's verdict on one card: the flags it carries and the notes behind them. */
export interface Memory {
  suppressedBy: string | null;
  rankLoweredBy: string | null;
  conflict: boolean;
  reviewDue: boolean;
  noteIds: string[];
}

/** A Relate zoned date-time as text (`...+03:00[Asia/Qatar]`) as an instant in ms. */
const instant = (text: string): number => Date.parse(text.replace(/\[[^\]]*\]$/, ""));

const text = (value: unknown): string | null => (typeof value === "string" ? value : null);
const str = (value: unknown): string => text(value) ?? "";

/** Oldest first: when it was recorded, then its id. */
function byOrder(a: Note, b: Note): number {
  return instant(a.recordedAt) - instant(b.recordedAt) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/** Decide a card from the notes in force on it. */
export function assess(notes: Iterable<Note>, safetyFloor: boolean): Memory {
  const ordered = [...notes].sort(byOrder);
  const due = ordered.some((n) => n.reviewDue);
  const current = ordered.filter((n) => !n.reviewDue);
  const hiding = current.filter((n) => SUPPRESSING_KINDS.includes(n.kind));
  const confirms = current.filter((n) => n.kind === "confirm");
  const holds = hiding.length > 0 && confirms.length === 0 && !due;
  const newest = holds ? (hiding.at(-1)?.id ?? null) : null;
  return {
    suppressedBy: safetyFloor ? null : newest,
    rankLoweredBy: safetyFloor ? newest : null,
    conflict: confirms.some((c) => hiding.some((h) => c.byRole !== h.byRole)),
    reviewDue: due,
    noteIds: [...new Set(ordered.map((n) => n.id))],
  };
}

function noteOf(row: Row): Note {
  return {
    card: str(row.card),
    safetyFloor: row.safety_floor === true,
    id: str(row.feedback),
    kind: str(row.kind),
    byRole: str(row.by_role),
    recordedAt: str(row.recorded_at),
    reviewDue: row.review_due === true,
  };
}

/** The notes in force on every card at `at` (the instant a command is recorded at). */
export function inForce(db: Database, statement: string, at: string): Note[] {
  const params: Params = { subject: null, at, known_at: null, limit: MAX_ROWS + 1 };
  const { rows } = run(db, statement, params);
  if (rows.length > MAX_ROWS) throw new Error(`More than ${String(MAX_ROWS)} notes are in force on cards; check the notes' scopes before reading memory.`);
  return rows.map(noteOf);
}

/** The parameters of `card_memory`; no notes is null. */
function params(card: string, at: string, verdict: Memory): Params {
  return {
    card,
    at,
    suppressed_by: verdict.suppressedBy,
    rank_lowered_by: verdict.rankLoweredBy,
    conflict: verdict.conflict,
    review_due: verdict.reviewDue,
    note_ids: verdict.noteIds.length ? verdict.noteIds : null,
  };
}

const same = (a: Memory, b: Memory) =>
  a.suppressedBy === b.suppressedBy &&
  a.rankLoweredBy === b.rankLoweredBy &&
  a.conflict === b.conflict &&
  a.reviewDue === b.reviewDue &&
  a.noteIds.length === b.noteIds.length &&
  a.noteIds.every((id, i) => id === b.noteIds[i]);

/** The statements memory runs: the catalogue's read of the notes in force, and `card_memory`. */
export interface MemoryStatements {
  inForce: string;
  verdict: string;
}

/** Record memory's verdict at `at` on every open card; returns the cards it changed. */
export function refresh(db: Database, statements: MemoryStatements, at: string): string[] {
  const cards = run(db, OPEN_CARDS, { limit: MAX_ROWS + 1 }).rows;
  if (cards.length > MAX_ROWS) throw new Error(`More than ${String(MAX_ROWS)} open cards; check the detectors before reading memory.`);
  const notes = new Map<string, Note[]>();
  for (const note of inForce(db, statements.inForce, at)) notes.set(note.card, [...(notes.get(note.card) ?? []), note]);
  const changed: string[] = [];
  for (const card of cards) {
    const id = str(card.card);
    const verdict = assess(notes.get(id) ?? [], card.safety_floor === true);
    const carried: Memory = {
      suppressedBy: text(card.suppressed_by),
      rankLoweredBy: text(card.rank_lowered_by),
      conflict: card.conflict === true,
      reviewDue: card.review_due === true,
      noteIds: Array.isArray(card.note_ids) ? card.note_ids.map(str) : [],
    };
    if (same(verdict, carried)) continue;
    if (run(db, statements.verdict, params(id, at, verdict)).rows.length !== 1) throw new Error(`Card ${id} refused memory's verdict.`);
    changed.push(id);
  }
  return changed;
}
