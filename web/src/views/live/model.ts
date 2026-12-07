/**
 * What the Live screen shows, from either mode: the `web_live_state` row of a live store (connected) or a frame of the
 * recorded run in the campus bundle (`live-run.json`, written by `barid.export.live` from a real replay of the scene).
 */
import type { Row } from "@/relate/types";

/** The counters a live run keeps, in the order the screen shows them, with the column each is read from. */
export const COUNTERS = [
  { key: "readings", label: "Kept" },
  { key: "duplicates", label: "Duplicates dropped" },
  { key: "rejects", label: "Rejected" },
  { key: "late", label: "Late" },
  { key: "revisions", label: "Windows reopened" },
  { key: "commands", label: "Commands applied" },
  { key: "commands_refused", label: "Commands refused" },
] as const;

export type CounterKey = (typeof COUNTERS)[number]["key"];

export interface LiveView {
  watermark: Date | null;
  clock: Date | null;
  derivedTo: Date | null;
  /** When the live twin last committed (connected), or when the player showed the frame (recorded); epoch ms. */
  committedAt: number | null;
  counts: Record<CounterKey, number>;
}

export interface Frame {
  watermark: string;
  clock: string;
  derived_to: string;
  readings: number;
  duplicates: number;
  rejects: number;
  late: number;
  revisions: number;
  commands: number;
  commands_refused: number;
  last_command: string | null;
  /** The cards this commit posted. */
  posted: string[];
}

export interface Recording {
  format: string;
  simulated: boolean;
  scene: { id: string; title: string; note: string; site: string; store: string; from: string; to: string; expect: string[] };
  source: string;
  messages: number;
  frames: Frame[];
  /** Each posted card as `agent_inbox` returned it when the run ended. */
  cards: Row[];
}

/** A store instant as text ("2026-01-02T06:00:00+03:00[Asia/Qatar]", or UTC with a "Z") as a Date. */
export function instantOf(text: unknown): Date | null {
  if (typeof text !== "string") return null;
  const at = new Date(text.replace(/\[.*\]$/, ""));
  return Number.isNaN(at.getTime()) ? null : at;
}

const count = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);

/** A `web_live_state` row, or a recorded frame, as the screen reads it. */
export function viewOf(row: Row | Frame, committedAt: number | null): LiveView {
  const r = row as Record<string, unknown>;
  return {
    watermark: instantOf(r.watermark),
    clock: instantOf(r.clock),
    derivedTo: instantOf(r.derived_to),
    committedAt,
    counts: Object.fromEntries(COUNTERS.map(({ key }) => [key, count(r[key])])) as Record<CounterKey, number>,
  };
}

/** The recording, checked enough that the player can trust it. */
export function recordingOf(json: unknown): Recording {
  const rec = json as Partial<Recording> | null;
  if (rec?.format !== "barid-live-run/1") throw new Error("live-run.json is not a recorded run this screen reads");
  if (!Array.isArray(rec.frames) || rec.frames.length === 0) throw new Error("the recorded run has no frames");
  if (!Array.isArray(rec.cards) || !rec.scene || typeof rec.scene.site !== "string") throw new Error("the recorded run names no site or cards");
  return rec as Recording;
}

/** A card row's id. */
const idOf = (row: Row): string => (typeof row.id === "string" ? row.id : "");

/** The cards posted up to and with frame `index`, newest first, as `agent_inbox` returned them. */
export function postedUpTo(rec: Recording, index: number): Row[] {
  const byId = new Map(rec.cards.map((c) => [idOf(c), c]));
  const ids = rec.frames.slice(0, index + 1).flatMap((f) => f.posted);
  return ids
    .reverse()
    .map((id) => byId.get(id))
    .filter((c): c is Row => c !== undefined);
}

/** The newest cards of a live store's inbox: by when they opened, newest first. */
export function newestCards(rows: readonly Row[], limit: number): Row[] {
  const at = (r: Row) => instantOf(r.opened_at)?.getTime() ?? 0;
  return [...rows].sort((a, b) => at(b) - at(a) || idOf(a).localeCompare(idOf(b))).slice(0, limit);
}

/** "1.2 s", "48 s", "3 min", "2 h": a lag in the fewest words. */
export function lagWords(ms: number): string {
  const s = Math.max(0, ms) / 1000;
  if (s < 10) return `${s.toFixed(1)} s`;
  if (s < 90) return `${String(Math.round(s))} s`;
  const min = s / 60;
  if (min < 90) return `${String(Math.round(min))} min`;
  return `${String(Math.round(min / 60))} h`;
}
