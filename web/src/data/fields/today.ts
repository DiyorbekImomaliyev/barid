import { useCallback, useContext, useEffect, useLayoutEffect, useState, useSyncExternalStore } from "react";
import { useSearchParams } from "react-router";

import { newCommand, openYourCopy, readCopy, useYourCopy, type ApplyResult, type CopyReader, type CopyState } from "@/data/commands";
import { decidedOn } from "@/data/decisions";
import { parseCard, type CardNote, type CardValue, type InboxCard, type NoteCommand, type ReasonCode, type Scope } from "@/data/contract";
import { SCREEN_READS } from "@/data/fields/registry";
import type { Status, Twin } from "@/data/model";
import { DataError, unreachableText } from "@/data/source";
import { bundleFile, SITE } from "@/data/fields/bundle";
import { forcedStateOf, type ForcedState } from "@/data/states";
import { ScreenContext, setReady } from "@/data/use-data";
import { dayYear } from "@/lib/format";
import type { Row, RunResult } from "@/relate/types";

/**
 * Today and Review, read from the visitor's own copy of the graph and from the bundle, never from a fixture:
 *
 * - the cards: `agent_inbox`, with each card's place and work order beside it (`web_today_context`);
 * - one card's evidence path (`web_today_path`) and what has been measured for it (`web_today_outcome`);
 * - how often the saving's range held on real meters: the bundle's `proofs.json`, copied from the committed report.
 *
 * `registry.ts` names each read (`SCREEN_READS`). The rows are shaped here; the views only draw.
 */

const INBOX_LIMIT = 500;

/** A date-time as the store writes it ("2025-12-21T07:00:00+03:00[Asia/Qatar]"), as a Date; null stays null. */
export function storeTime(value: string | null | undefined): Date | null {
  if (!value) return null;
  const date = new Date(value.replace(/\[[^\]]*\]$/, ""));
  return Number.isNaN(date.getTime()) ? null : date;
}

// --- The cards and their context -----------------------------------------------------------------------------

export interface Named {
  id: string;
  name: string | null;
}

export interface CardPlace {
  building: Named | null;
  floors: Named[];
  unit: (Named & { kind: string }) | null;
  /** The work order approval opens or joins; `status` is null while it does not exist yet. */
  workOrder: { id: string; status: string | null };
}

export interface TodayItem {
  card: InboxCard;
  place: CardPlace | null;
}

function record(value: unknown, what: string): Record<string, unknown> {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw new Error(`${what} is not a map`);
  return value as Record<string, unknown>;
}

const text = (value: unknown): string | null => (typeof value === "string" ? value : null);

function named(value: unknown, what: string): Named {
  const v = record(value, what);
  if (typeof v.id !== "string") throw new Error(`${what} has no id`);
  return { id: v.id, name: text(v.name) };
}

/** `web_today_context`: each card's place and work order, by card id. */
export function placesOf({ rows }: Pick<RunResult, "rows">): Map<string, CardPlace> {
  return new Map(
    rows.map((row): [string, CardPlace] => {
      if (typeof row.card !== "string") throw new Error("a context row names no card");
      if (!Array.isArray(row.floors)) throw new Error(`the floors of ${row.card} are not a list`);
      const unit = row.unit === null ? null : record(row.unit, "a card's unit");
      const order = record(row.work_order, "a card's work order");
      return [
        row.card,
        {
          building: row.building === null ? null : named(row.building, "a card's building"),
          floors: row.floors.map((f) => named(f, "a floor")),
          unit: unit ? { ...named(unit, "a card's unit"), kind: text(unit.kind) ?? "" } : null,
          workOrder: { id: text(order.id) ?? "", status: text(order.status) },
        },
      ];
    }),
  );
}

/** `agent_inbox` joined to `web_today_context`: every card, checked against the inbox card contract, in rank order. */
export function itemsOf(inbox: Pick<RunResult, "rows">, context: Pick<RunResult, "rows">): TodayItem[] {
  const places = placesOf(context);
  return inbox.rows.map((row) => {
    const card = parseCard(row);
    return { card, place: places.get(card.id) ?? null };
  });
}

/** A fault still running on the last day of data. */
export const isRunning = (card: InboxCard): boolean => card.finding.status === "open";

/** An undecided card: nobody has decided it and no note has put it aside. */
export const needsYou = (card: InboxCard): boolean => card.state === "new";

/** Today's "Needs you": a fault still running that nobody has decided. */
export const runningNew = (card: InboxCard): boolean => needsYou(card) && isRunning(card);

/** An undecided card whose fault has ended: listed under All, behind the running ones. */
export const endedUndecided = (card: InboxCard): boolean => needsYou(card) && !isRunning(card);

/** Where a card's fault stands, in a few words: "Running since 3 Oct 2026" or "Ended 8 Feb 2026". */
export function standingOf(card: InboxCard): { running: boolean; text: string } {
  const running = isRunning(card);
  const at = storeTime(running ? card.finding.first_seen : card.finding.last_seen);
  const date = at ? ` ${running ? "since " : ""}${dayYear(at)}` : "";
  return { running, text: `${running ? "Running" : "Ended"}${date}` };
}

/** The one line a page says about approving; it is not repeated on the cards. */
export const APPROVING_LINE = "Approving opens a work order and starts the measurement. Barid never touches equipment.";

/** Tonight's line: no meter sees a guest room, so most of its cards are watched rather than measured. */
export const APPROVING_LINE_HOTEL = "Approving opens a work order; Barid then measures or watches the result. Barid never touches equipment.";

/** The one sentence the store wrote on what approving does. */
export function effectLines(card: InboxCard): string[] {
  return card.effect_text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/**
 * A card on a place no meter sees (a guest room): approving it is followed by watching whether the finding stops, not
 * by a measurement. The store's effect sentence says so in these words (`effect_text` in `barid.agent.inbox`).
 */
export const isWatched = (card: InboxCard): boolean => card.effect_text.includes("as no meter sees it");

/** A finding with a saving to win is waste; one with no saving to estimate is a fault to fix. */
export const statusOf = (card: InboxCard): Status => (card.value.basis === "none" ? "fault" : "waste");

// --- The figure ----------------------------------------------------------------------------------------------------

export type Figure =
  | { kind: "none"; note: string | null }
  | {
      kind: "kwh";
      what: CardValue["what"];
      basis: "measured" | "estimate";
      /** Electricity, kWh. */
      kwh: number;
      low: number | null;
      high: number | null;
      /** Money as the store priced it, in QAR; the views show it in the viewer's currency. */
      qar: number | null;
      /** The period in two or three words ("a year"), or null when the store's period says it better in full. */
      frame: string | null;
      period: string | null;
      simulated: boolean;
      note: string | null;
    };

/** The store's period in the reader's words, when it is one of the store's kinds: a year ahead, or while it ran. */
export function frameOf(period: string | null): string | null {
  if (!period) return null;
  if (/^per year\b/.test(period)) return "a year";
  if (/^the fault window\b/.test(period)) return "while it ran";
  if (/^the finding's \d+ unscheduled hours\b/.test(period)) return "while it ran";
  if (/^each zone's own flagged hours\b/.test(period)) return "while it ran";
  return null;
}

/** A card's one headline figure: electricity in kWh, or why there is none. */
export function figureOf(value: CardValue, running = true): Figure {
  if (value.basis === "none" || value.kwh === null) return { kind: "none", note: value.note };
  return {
    kind: "kwh",
    what: value.what,
    basis: value.basis,
    kwh: value.kwh,
    low: value.low,
    high: value.high,
    qar: value.qar,
    // A fault that has ended is read as what it cost while it ran, not as a year ahead.
    frame: running ? frameOf(value.period) : "while it ran",
    period: value.period,
    simulated: value.simulated,
    note: value.note,
  };
}

// --- Where, in words -------------------------------------------------------------------------------------------------

/** The kind of a graph node in the building's words. */
export const KIND_WORD: Readonly<Record<string, string>> = {
  CoolingPlant: "Cooling plant",
  ETS: "Cooling station",
  AHU: "Air unit",
  MAU: "Fresh-air unit",
  FCU: "Fan coil",
  VAV: "Air box",
  Zone: "Room group",
  Rooms: "Rooms",
  Rule: "What Barid checked",
  Finding: "What it found",
};

/** "level 1" from "Lecture Hall, level 1": the building is said once, before the floor. */
function floorWord(floor: Named, building: Named | null): string {
  const name = floor.name ?? floor.id;
  return building?.name && name.startsWith(`${building.name}, `) ? name.slice(building.name.length + 2) : name;
}

/** The place in at most three short parts: building, floors, and the unit when it is not a room group. */
export function placeParts(item: TodayItem): { label: string; ids: string }[] {
  const { place, card } = item;
  if (!place) return card.where.building ? [{ label: card.where.building, ids: card.where.building }] : [];
  const parts: { label: string; ids: string }[] = [];
  if (place.building) parts.push({ label: place.building.name ?? place.building.id, ids: place.building.id });
  if (place.floors.length) {
    const words = place.floors.map((f) => floorWord(f, place.building));
    const label = words.length === 1 ? (words[0] ?? "") : `${words.slice(0, -1).join(", ").replace(/^level /, "levels ")} and ${(words.at(-1) ?? "").replace(/^level /, "")}`;
    parts.push({ label, ids: place.floors.map((f) => f.id).join(", ") });
  }
  if (place.unit && place.unit.kind !== "Zone") {
    parts.push({ label: place.unit.name ?? `${KIND_WORD[place.unit.kind] ?? place.unit.kind} ${place.unit.id}`, ids: place.unit.id });
  } else if (card.where.zones.length) {
    const n = card.where.zones.length;
    parts.push({ label: `${String(n)} room ${n === 1 ? "group" : "groups"}`, ids: card.where.zones.join(", ") });
  }
  return parts;
}

/**
 * The place in one line, for a file: the store's own name for it, then the building and floors. A card that groups guest
 * rooms names its floors itself ("Levels 18–23"); its rooms are counted apart.
 */
export function placeLine(item: TodayItem): string {
  const parts = item.card.where.rooms === undefined ? placeParts(item).slice(0, 2).map((p) => p.label) : [];
  return [...new Set([item.card.where.place ?? "", ...parts].filter(Boolean))].join(", ");
}

// --- What a decision changes in the graph -------------------------------------------------------------------------

export interface GraphChange {
  /** The node, by id; a node the command makes reads "new". */
  entity: string;
  label: string;
  added: boolean;
  props: { name: string; before: string | null; after: string }[];
  /** Relationships it gains, as `TYPE target`. */
  links: string[];
}

/**
 * The graph change an approval makes, as the approve statement writes it (`queries/commands/command_approve.cypher`):
 * a Decision that DECIDES the card and AUTHORISES its work order, the work order opened (or moved from proposed to
 * approved), the card's state, and one ledger event.
 */
export function approvalChange(item: TodayItem, role: string): GraphChange[] {
  const { card, place } = item;
  const order = place?.workOrder ?? { id: card.work_order, status: null };
  const decision = "D-<this approval>";
  const work: GraphChange =
    order.status === null
      ? {
          entity: order.id,
          label: "Intervention",
          added: true,
          props: [{ name: "status", before: null, after: "approved" }],
          links: place?.unit ? [`APPLIED_TO ${place.unit.id}`] : [],
        }
      : {
          entity: order.id,
          label: "Intervention",
          added: false,
          props: order.status === "proposed" ? [{ name: "status", before: "proposed", after: "approved" }] : [],
          links: [],
        };
  return [
    {
      entity: decision,
      label: "Decision",
      added: true,
      props: [
        { name: "kind", before: null, after: "approve" },
        { name: "role", before: null, after: role },
      ],
      links: [`DECIDES ${card.id}`, `AUTHORISES ${order.id}`],
    },
    work,
    { entity: card.id, label: "InboxItem", added: false, props: [{ name: "state", before: card.state, after: "approved" }], links: [] },
    { entity: "LedgerEvent", label: "LedgerEvent", added: true, props: [{ name: "kind", before: null, after: "decided" }], links: [] },
  ];
}

/** One change as the Python preview prints it: `+` for a new node, `~` for a changed one. */
export function changeLines(change: GraphChange): string[] {
  const head = `${change.added ? "+" : "~"} ${change.label} ${change.entity}`;
  const props = change.props.map((p) => (p.before === null ? `    ${p.name}: ${p.after}` : `    ${p.name}: ${p.before} -> ${p.after}`));
  return [head, ...props, ...change.links.map((l) => `    -[:${l.split(" ", 1)[0] ?? ""}]-> ${l.slice(l.indexOf(" ") + 1)}`)];
}

// --- Dismissing as expected use -----------------------------------------------------------------------------------

/** The store's pick-list for a dismissal (`reason_code`), in the person's words. */
export const REASONS: readonly { code: ReasonCode; label: string; sub: string }[] = [
  { code: "expected_use", label: "Expected use", sub: "Staff or an event are using the rooms" },
  { code: "already_fixed", label: "Already fixed", sub: "Someone changed it outside Barid" },
  { code: "wrong", label: "Barid is wrong", sub: "The readings or the reasoning are wrong" },
  { code: "not_now", label: "Not now", sub: "Real, but it waits" },
];

/** A reason code in the person's words. */
export const reasonWord = (code: ReasonCode | null): string => REASONS.find((r) => r.code === code)?.label ?? "no reason";

/** Days until an expected-use note asks "still true?" (`barid.agent.commands.REVIEW_DAYS`). */
export const REVIEW_DAYS = 30;

/** Note scopes, narrowest first. */
const LEVELS: readonly Scope[] = ["unit", "zone", "building", "site"];

export type ExpectFields = Pick<NoteCommand, "reason" | "scope" | "review_at" | "rule_ids">;

/**
 * The note a dismissal as expected use leads to, prefilled for the person to confirm, as Python's `expect_from`
 * writes it: about the narrowest place the card names, silencing only the card's rule, reviewed 30 days later.
 */
export function expectFrom(card: InboxCard, dismissal: { at: string; reason?: string | undefined }): ExpectFields {
  const scope = LEVELS.find((level) => card.where[level] !== null) ?? "site";
  const review = new Date(`${dismissal.at.slice(0, 10)}T00:00:00Z`);
  review.setUTCDate(review.getUTCDate() + REVIEW_DAYS);
  return {
    reason: dismissal.reason ?? `Expected use: ${card.title}.`,
    scope,
    review_at: review.toISOString().slice(0, 10),
    ...(card.finding.rule ? { rule_ids: [card.finding.rule] } : {}),
  };
}

/** The command that writes each stored kind of note again; a false alarm has no command of its own. */
const NOTE_COMMAND: Readonly<Record<CardNote["kind"], NoteCommand["kind"] | null>> = { expected: "expect", confirm: "confirm", note: "note", false_alarm: null };

/** A note's command kind, or null where no command writes it. */
export const commandKindOf = (note: CardNote): NoteCommand["kind"] | null => NOTE_COMMAND[note.kind];

/**
 * A note said again, as the same person's command: its text, scope and end as stored. Writing it supersedes the note
 * it repeats (same role, place and rule), so it puts a retracted note back or, with `renew`, asks again later.
 */
export function sayAgain(card: InboxCard, note: CardNote, renew?: Date): ExpectFields & Pick<NoteCommand, "valid_to"> {
  const review = renew ? new Date(renew.getTime() + REVIEW_DAYS * 86_400_000).toISOString().slice(0, 10) : (note.review_at?.slice(0, 10) ?? null);
  return {
    reason: note.text,
    scope: note.scope,
    ...(review ? { review_at: review } : {}),
    ...(!renew && !review && note.valid_to ? { valid_to: note.valid_to.replace(/\[[^\]]*\]$/, "") } : {}),
    ...(card.finding.rule ? { rule_ids: [card.finding.rule] } : {}),
  };
}

// --- The evidence path ------------------------------------------------------------------------------------------------

export interface PathStep {
  step: number;
  kind: string;
  ids: string[];
  name: string | null;
  detail: Record<string, unknown>;
}

/** `web_today_path`: the steps from the cooling plant to the finding, in order. */
export function pathOf({ rows }: Pick<RunResult, "rows">): PathStep[] {
  return rows.map((row: Row) => {
    if (typeof row.step !== "number" || typeof row.kind !== "string" || !Array.isArray(row.ids)) throw new Error("a path row is not a step");
    return {
      step: row.step,
      kind: row.kind,
      ids: row.ids.map(String),
      name: text(row.name),
      detail: row.detail === null ? {} : record(row.detail, "a step's detail"),
    };
  });
}

// --- What has been measured -----------------------------------------------------------------------------------------

export interface Outcome {
  id: string;
  verdict: string | null;
  verdictReason: string | null;
  kwh: number;
  low: number | null;
  high: number | null;
  /** The interval is the placebo-calibrated one (true) or Guideline 14's own (false). */
  calibrated: boolean;
  levelPct: number;
  qar: number | null;
  savedPct: number | null;
  from: string | null;
  to: string | null;
  meter: string | null;
  meetsG14: boolean | null;
  /** In a simulation the true saving is known: whether the interval holds it; null on real data. */
  trueInInterval: boolean | null;
  simulated: boolean;
}

export interface Measured {
  own: boolean;
  workOrder: { id: string; title: string | null; status: string | null; appliedFrom: string | null };
  outcome: Outcome | null;
  /** The meter that bounds the work order's frozen M&V plan, measured or not; null before a plan is frozen. */
  planMeter: string | null;
}

const num = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);
const bool = (value: unknown): boolean | null => (typeof value === "boolean" ? value : null);

function outcomeOf(value: unknown): Outcome | null {
  if (value === null) return null;
  const o = record(value, "an outcome");
  const kwh = num(o.kwh);
  if (typeof o.id !== "string" || kwh === null) throw new Error("an outcome has no id or saving");
  return {
    id: o.id,
    verdict: text(o.verdict),
    verdictReason: text(o.verdict_reason),
    kwh,
    low: num(o.low),
    high: num(o.high),
    calibrated: o.calibrated === true,
    levelPct: num(o.level_pct) ?? 90,
    qar: num(o.qar),
    savedPct: num(o.saved_pct),
    from: text(o.reporting_start),
    to: text(o.reporting_end),
    meter: text(o.meter),
    meetsG14: bool(o.meets_g14),
    trueInInterval: bool(o.true_in_interval),
    simulated: o.simulated === true,
  };
}

/** `web_today_outcome`: the card's own work order first, then earlier work orders on the same place. */
export function measuredOf({ rows }: Pick<RunResult, "rows">): Measured[] {
  return rows.map((row) => {
    const w = record(row.work_order, "a work order");
    return {
      own: row.own === true,
      workOrder: { id: text(w.id) ?? "", title: text(w.title), status: text(w.status), appliedFrom: text(w.applied_from) },
      outcome: outcomeOf(row.outcome),
      planMeter: row.plan !== null && typeof row.plan === "object" ? text((row.plan as Record<string, unknown>).meter) : null,
    };
  });
}

// --- proofs.json ------------------------------------------------------------------------------------------------------

export interface Proofs {
  title: string;
  /** The committed report the figures are copied from, and the command that writes it. */
  source: string;
  reproduce: string;
  data: string;
  licence: string;
  simulated: boolean;
  levelPct: number;
  targetPct: number;
  /** Held-out meters whose interval held their true saving of zero, pooled over every site. */
  covered: number;
  units: number;
  coveragePct: number;
  /** The 95 % binomial range of that coverage. */
  coverageRange: [number, number];
  withinTarget: boolean;
}

export const PROOFS_FORMAT = "barid-proofs/1";

/** The bundle's `proofs.json`, read exactly as the export wrote it. */
export function proofsOf(json: unknown): Proofs {
  const root = record(json, "proofs.json");
  if (root.format !== PROOFS_FORMAT) throw new Error(`proofs.json is ${String(root.format)}, not ${PROOFS_FORMAT}`);
  const s = record(root.savings_interval, "the savings interval proof");
  const pooled = record(record(s.coverage, "its coverage").pooled, "its pooled coverage");
  const range = pooled.binomial_95_pct;
  const figures = [num(s.level_pct), num(record(s.target, "its target").coverage_pct), num(pooled.covered), num(pooled.units), num(pooled.coverage_pct)];
  if (figures.some((f) => f === null) || !Array.isArray(range) || range.length !== 2) throw new Error("proofs.json lacks a coverage figure");
  const [levelPct, targetPct, covered, units, coveragePct] = figures as number[];
  return {
    title: text(s.title) ?? "",
    source: text(s.source) ?? "",
    reproduce: text(s.reproduce) ?? "",
    data: text(s.data) ?? "",
    licence: text(s.licence) ?? "",
    simulated: s.simulated === true,
    levelPct: levelPct ?? 0,
    targetPct: targetPct ?? 0,
    covered: covered ?? 0,
    units: units ?? 0,
    coveragePct: coveragePct ?? 0,
    coverageRange: [Number(range[0]), Number(range[1])],
    withinTarget: pooled.within_target === true,
  };
}

// --- The twin's colours ---------------------------------------------------------------------------------------------

const RANK: Readonly<Record<Status, number>> = { fault: 5, waste: 4, verify: 3, ok: 2, dismissed: 1 };

function raise(map: Map<string, Status>, key: string | null | undefined, status: Status) {
  if (!key) return;
  const now = map.get(key);
  if (!now || RANK[status] > RANK[now]) map.set(key, status);
}

/** The twin coloured by the cards that need someone: each card's zones, floors and building take its status. */
export function twinOf(items: readonly TodayItem[], asOf: Date): Twin {
  const twin: Twin = { asOf, openFaults: [], zoneStatus: new Map(), floorStatus: new Map(), buildingStatus: new Map(), floorFaults: new Map() };
  for (const { card, place } of items) {
    if (!needsYou(card)) continue;
    const status = statusOf(card);
    for (const zone of card.where.zones) raise(twin.zoneStatus, zone, status);
    for (const floor of place?.floors ?? []) raise(twin.floorStatus, floor.id, status);
    raise(twin.buildingStatus, place?.building?.id ?? card.where.building, status);
  }
  return twin;
}

// --- Deciding, on the copy -------------------------------------------------------------------------------------------

/** The person's commands on their way to a copy; reads made in the background wait for them (`whenQuiet`). */
let commanding = 0;
const onQuiet: (() => void)[] = [];

async function command(site: string, work: () => Promise<ApplyResult>): Promise<ApplyResult> {
  commanding += 1;
  try {
    const result = await work();
    // Settings says which copies hold decisions made here, without opening them.
    if (result.status === "applied") decidedOn(site);
    return result;
  } finally {
    commanding -= 1;
    if (!commanding) for (const resume of onQuiet.splice(0)) resume();
  }
}

const idle = () =>
  new Promise<void>((resolve) => {
    if (typeof requestIdleCallback === "function") requestIdleCallback(() => resolve(), { timeout: 1_500 });
    else setTimeout(resolve, 50);
  });

/**
 * Resolves at a quiet moment: the browser idle and no command of the person's on its way to a copy. A read that only
 * adds to the screen (the queries "How the graph helped" profiles) awaits it before each run, so an Approve pressed
 * meanwhile waits behind at most the one run already in the engine.
 */
export async function whenQuiet(): Promise<void> {
  for (;;) {
    if (commanding) await new Promise<void>((resume) => onQuiet.push(resume));
    await idle();
    if (!commanding) return;
  }
}

/**
 * The decisions Today and Review make, each one command applied to the visitor's copy with the statement Python uses.
 * An approval can be undone (a withdrawal supersedes it and the card needs a decision again); a dismissal is final; an
 * expected-use note can be retracted.
 */
export const decideOn = (site: string = SITE) => ({
  approve: (card: string, reason?: string): Promise<ApplyResult> =>
    command(site, async () => (await openYourCopy(site)).apply(newCommand("approve", card, reason ? { reason } : {}))),
  withdraw: (card: string): Promise<ApplyResult> => command(site, async () => (await openYourCopy(site)).undo(card, "Approval undone in Barid.")),
  dismiss: (card: string, code: ReasonCode, note: string): Promise<ApplyResult> =>
    command(site, async () => (await openYourCopy(site)).apply(newCommand("dismiss", card, { reason_code: code, ...(note ? { reason: note } : {}) }))),
  expect: (card: string, fields: ExpectFields): Promise<ApplyResult> => command(site, async () => (await openYourCopy(site)).apply(newCommand("expect", card, fields))),
  retract: (note: string, reason = "Note undone in Barid."): Promise<ApplyResult> =>
    command(site, async () => (await openYourCopy(site)).apply(newCommand("retract", note, { reason }))),
  /** A note written (again) on a card: `kind` is its command's kind. */
  say: (card: string, kind: NoteCommand["kind"], fields: ReturnType<typeof sayAgain>): Promise<ApplyResult> =>
    command(site, async () => (await openYourCopy(site)).apply(newCommand(kind, card, fields))),
});

/** The campus's decisions, which Today and Review make. */
export const decide = decideOn();

/** The note an applied note command made (`F-<command id>`), from its row. */
export const noteOf = (result: ApplyResult): string | null =>
  result.status === "refused" ? null : typeof result.row.feedback === "string" ? result.row.feedback : null;

// --- Reading it, on the copy and from the bundle --------------------------------------------------------------------

export type Read<T> = { phase: "loading" } | { phase: "ready"; value: T } | { phase: "error"; error: Error };

export interface Inbox {
  items: TodayItem[];
  /** The two runs behind the cards: rows, digest and the engine's time. */
  runs: { inbox: RunResult; places: RunResult };
  /** Milliseconds from the page's start to these cards. */
  at: number;
}

/** The last inbox read on a site's copy, shared by its screens and the rail's count. */
interface InboxStore {
  read: Read<Inbox>;
  listeners: Set<() => void>;
  subscribe: (listener: () => void) => () => void;
}

const stores = new Map<string, InboxStore>();

function storeOf(site: string): InboxStore {
  let store = stores.get(site);
  if (!store) {
    const listeners = new Set<() => void>();
    store = {
      read: { phase: "loading" },
      listeners,
      subscribe: (listener) => {
        listeners.add(listener);
        return () => {
          listeners.delete(listener);
        };
      },
    };
    stores.set(site, store);
  }
  return store;
}

function publish(site: string, next: Read<Inbox>) {
  const store = storeOf(site);
  store.read = next;
  for (const listener of store.listeners) listener();
}

async function readInbox(copy: CopyReader): Promise<Inbox> {
  const [cards, places] = await Promise.all([
    copy.run(SCREEN_READS.inbox.query, { building: null, limit: INBOX_LIMIT }),
    copy.run(SCREEN_READS.places.query, { limit: INBOX_LIMIT }),
  ]);
  return { items: itemsOf(cards, places), runs: { inbox: cards, places }, at: performance.now() };
}

const asError = (error: unknown) => (error instanceof Error ? error : new Error(String(error)));

/** The state forced with `?state=` (`data/states.ts`), so every state of these reads can be seen and tested. */
function useForcedState(): ForcedState | null {
  return forcedStateOf(useSearchParams()[0]);
}

const never: Read<never> = { phase: "loading" };

/** A read as the forced state shows it: never settling, failing to reach the data, or settled with nothing in it. */
function forced<T>(state: ForcedState | null, read: Read<T>, empty: (value: T) => T): Read<T> {
  if (state === "loading") return never;
  if (state === "error") return { phase: "error", error: new DataError("unreachable", unreachableText()) };
  if (state === "empty" && read.phase === "ready") return { phase: "ready", value: empty(read.value) };
  return read;
}

/**
 * The cards on the visitor's copy, read again after every decision and reset. Opens the copy on first use; the last
 * read stays on screen while the next one runs.
 */
export function useInbox(site: string = SITE): { copy: CopyState; inbox: Read<Inbox>; retry: () => void } {
  const copy = useYourCopy(site);
  const store = storeOf(site);
  const current = forced(useForcedState(), useSyncExternalStore(store.subscribe, () => store.read), (value) => ({ ...value, items: [] }));
  const { phase, readable, decisions, error } = copy;
  useEffect(() => {
    if (phase === "failed" && error) publish(site, { phase: "error", error });
    if (!readable) return;
    let live = true;
    readCopy(site)
      .then(readInbox)
      .then(
        (value) => {
          if (live) publish(site, { phase: "ready", value });
        },
        (failure: unknown) => {
          if (live) publish(site, { phase: "error", error: asError(failure) });
        },
      );
    return () => {
      live = false;
    };
  }, [site, phase, readable, decisions, error]);
  const retry = useCallback(() => {
    publish(site, { phase: "loading" });
    openYourCopy(site).catch(() => undefined);
  }, [site]);
  return { copy, inbox: current, retry };
}

/** Marks the screen ready for the browser tests once its figures are drawn, and unready while they load. */
export function useScreenReady(ready: boolean) {
  const onScreen = useContext(ScreenContext);
  useLayoutEffect(() => {
    if (onScreen) setReady(ready);
  }, [onScreen, ready]);
}

/** The last day the copy's data covers (`agent_store_horizon`), for the top bar of Today and Review. */
export function useStoreHorizon(): Date | null {
  const { readable } = useYourCopy();
  const [day, setDay] = useState<Date | null>(null);
  useEffect(() => {
    if (!readable) return;
    let live = true;
    readCopy()
      .then((copy) => copy.run(SCREEN_READS.horizon.query, {}))
      .then(
        ({ rows }) => {
          const last = text(rows[0]?.last_day);
          if (live && last) setDay(new Date(`${last}T12:00:00+03:00`));
        },
        () => undefined,
      );
    return () => {
      live = false;
    };
  }, [readable]);
  return day;
}

/** The site's cards as last read on its copy, or null before Today, Tonight or Review read them. Opens nothing. */
export function readItems(site: string = SITE): readonly TodayItem[] | null {
  const { read } = storeOf(site);
  return read.phase === "ready" ? read.value.items : null;
}

/** How many cards need the visitor, once Today or Review has read them; null before. Opens nothing. */
export function useNeedsYouCount(site: string = SITE): number | null {
  const store = storeOf(site);
  const current = useSyncExternalStore(store.subscribe, () => store.read);
  return current.phase === "ready" ? current.value.items.filter((i) => runningNew(i.card)).length : null;
}

export interface CardDetail {
  path: PathStep[];
  measured: Measured[];
  runs: { path: RunResult; measured: RunResult };
}

/** One card's evidence path and what has been measured for it, read on the site's copy and again after each decision. */
export function useCardDetail(card: string | null, site: string = SITE): Read<CardDetail> {
  const forcedState = useForcedState();
  const { phase, readable, decisions } = useYourCopy(site);
  const [state, setState] = useState<{ card: string | null; read: Read<CardDetail> }>({ card, read: { phase: "loading" } });
  useEffect(() => {
    if (!readable || !card) return;
    let live = true;
    readCopy(site)
      .then((copy) => Promise.all([copy.run(SCREEN_READS.path.query, { card }), copy.run(SCREEN_READS.measured.query, { card })]))
      .then(
        ([path, measured]) => {
          if (live) setState({ card, read: { phase: "ready", value: { path: pathOf(path), measured: measuredOf(measured), runs: { path, measured } } } });
        },
        (failure: unknown) => {
          if (live) setState({ card, read: { phase: "error", error: asError(failure) } });
        },
      );
    return () => {
      live = false;
    };
  }, [site, phase, readable, decisions, card]);
  return forced(forcedState, state.card === card ? state.read : never, (value) => value);
}

function useBundle<T>(name: string, shape: (json: unknown) => T, site: string = SITE): Read<T> {
  const [read, setRead] = useState<Read<T>>({ phase: "loading" });
  useEffect(() => {
    let live = true;
    bundleFile(name, site).then(
      (json) => {
        if (!live) return;
        try {
          setRead({ phase: "ready", value: shape(json) });
        } catch (failure) {
          setRead({ phase: "error", error: asError(failure) });
        }
      },
      (failure: unknown) => {
        if (live) setRead({ phase: "error", error: asError(failure) });
      },
    );
    return () => {
      live = false;
    };
  }, [name, shape, site]);
  return read;
}

/** The interval's coverage on real meters, from the bundle's `proofs.json`. */
export function useProofs(site: string = SITE): Read<Proofs> {
  return useBundle(SCREEN_READS.proofs.file, proofsOf, site);
}

export interface Statement {
  title: string;
  statement: string;
}

function statementsOf(json: unknown): Map<string, Statement> {
  const queries = record(json, "catalog.json").queries;
  if (!Array.isArray(queries)) throw new Error("catalog.json has no queries");
  return new Map(
    queries.map((q) => {
      const v = record(q, "a catalogue entry");
      return [String(v.id), { title: text(v.title) ?? String(v.id), statement: text(v.statement) ?? "" }];
    }),
  );
}

/** The bundle's catalogue statements, by id: the Cypher a query chip and "Show why" print. */
export function useStatements(): Read<Map<string, Statement>> {
  return useBundle("catalog.json", statementsOf);
}
