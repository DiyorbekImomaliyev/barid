import { useEffect, useMemo, useState } from "react";

import { openYourCopy } from "@/data/commands";
import { needsYou, statusOf, twinOf, useInbox, type Read, type TodayItem } from "@/data/fields/today";
import { faultStatus, isOpenAt, type Status, type Twin } from "@/data/model";
import { namesOf, type Names } from "@/data/names";
import { coldZonesAt } from "@/data/readings";
import { EXPLORE_FIELDS, type ExploreData } from "@/data/source";
import type { Fault } from "@/data/types";
import { useData } from "@/data/use-data";
import type { RunResult } from "@/relate/types";

/**
 * Explore on the store: the campus, its clock and readings from the Dataset (`EXPLORE_FIELDS`, none a fixture), and
 * the findings from the visitor's copy of the graph, the same cards Today lists (`agent_inbox`, `web_today_context`).
 * A finding is selected by its card id, the id Today's links carry.
 */

/** A card, where it is on the campus. */
export interface ExploreFinding {
  /** The card id ("C-<finding id>"), the id Today and Review use. */
  id: string;
  title: string;
  status: Status;
  building: string | null;
  floors: string[];
  zones: string[];
  /** The air unit or cooling station the card's finding is on; null for a finding on its room groups. */
  unit: string | null;
  item: TodayItem;
}

export function findingOf(item: TodayItem): ExploreFinding {
  const { card, place } = item;
  return {
    id: card.id,
    title: card.title,
    status: statusOf(card),
    building: place?.building?.id ?? card.where.building ?? null,
    floors: place?.floors.map((f) => f.id) ?? [],
    zones: card.where.zones,
    unit: place?.unit && place.unit.kind !== "Zone" ? place.unit.id : null,
    item,
  };
}

export interface ExploreState {
  data: ExploreData;
  asOf: Date;
  names: Names;
  /** The copy's read: loading, failed, or every card in rank order. */
  inbox: Read<readonly TodayItem[]>;
  /** The cards that need someone, in Today's order; empty until the copy is read. */
  needs: readonly ExploreFinding[];
  /** Every card in the copy, decided ones too: a link may name a card already approved. */
  all: readonly ExploreFinding[];
  /** The campus coloured by those cards. */
  twin: Twin;
  retry: () => void;
}

/**
 * The finding a link names: any card by its id, or (from an older link) a judgment id, which picks the first card that
 * needs someone it explains, on the link's floor when it names one. With no finding named, the first card that needs
 * someone; "none" is none.
 */
export function pickFinding(
  { needs, all }: Pick<ExploreState, "needs" | "all">,
  param: string | null,
  floor: string | null = null,
): ExploreFinding | null {
  if (param === "none") return null;
  if (!param) return needs[0] ?? null;
  const byCard = all.find((f) => f.id === param);
  if (byCard) return byCard;
  const explained = needs.filter((f) => f.item.card.judgment === param);
  return explained.find((f) => floor !== null && f.floors.includes(floor)) ?? explained[0] ?? null;
}

/** The room groups a fault open at `t` is on, or (for a unit's fault) the room groups it serves. */
export function faultZonesAt(faults: readonly Fault[], t: number): Set<string> {
  const at = new Date(t);
  return new Set(faults.filter((f) => isOpenAt(f, at)).flatMap((f) => (f.equipment_kind === "Zone" ? [f.equipment, ...f.zones] : f.zones)));
}

/**
 * The finding's room groups where its own rule's fault is open at `t`: the 3D lights only those while the time stands
 * there. Null when the store holds no fault of that rule on room groups (the finding lights all of its room groups).
 */
export function activeZonesAt(faults: readonly Fault[], finding: Pick<ExploreFinding, "zones" | "item">, t: number): string[] | null {
  const rule = finding.item.card.finding.rule;
  const own = rule ? faults.filter((f) => f.rule_id === rule) : [];
  if (!own.length || !finding.zones.length) return null;
  const open = faultZonesAt(own, t);
  return finding.zones.filter((z) => open.has(z));
}

/** Room groups a waste fault is open on at `t`: the hours the 3D and the graph light a finding's room groups. */
export const wastingZonesAt = (faults: readonly Fault[], t: number): Set<string> =>
  faultZonesAt(
    faults.filter((f) => faultStatus(f) === "waste"),
    t,
  );

/**
 * Room groups too cold while empty at `t`: a below-target alarm open at the same hour as a waste fault on the room
 * group. Nobody is there to feel it; the cooling is the waste.
 */
export function coldWhileEmptyAt(faults: readonly Fault[], t: number): Set<string> {
  const wasting = wastingZonesAt(faults, t);
  return new Set([...coldZonesAt({ faults }, t)].filter((z) => wasting.has(z)));
}

// --- The judgment behind a card, on the copy ---------------------------------------------------------------------

/** What the agent was asked, what it concluded and the query runs that back it (`agent_judgment_trace`). */
export interface JudgmentTrace {
  id: string;
  question: string;
  claim: string;
  confidence: number;
  model: string;
  runs: { id: string; query: string; params: Record<string, unknown>; rows: number }[];
}

/** A query run's parameters as the ledger stored them (JSON text); unreadable text is no parameters. */
function paramsOf(json: unknown): Record<string, unknown> {
  if (typeof json !== "string") return {};
  try {
    const value: unknown = JSON.parse(json);
    return value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

export function traceOf({ rows }: Pick<RunResult, "rows">): JudgmentTrace | null {
  const row = rows[0];
  if (!row) return null;
  const j = row.judgment;
  if (j === null || typeof j !== "object" || Array.isArray(j)) throw new Error("a judgment trace has no judgment");
  const { id, question, claim, confidence, model } = j as Record<string, unknown>;
  if (typeof id !== "string" || typeof claim !== "string") throw new Error("a judgment has no id or claim");
  const runs = (Array.isArray(row.evidence) ? row.evidence : []).map((value: unknown) => {
    const r = (value ?? {}) as Record<string, unknown>;
    return { id: String(r.id), query: String(r.query_id), params: paramsOf(r.params_json), rows: typeof r.row_count === "number" ? r.row_count : 0 };
  });
  return {
    id,
    question: typeof question === "string" ? question : "",
    claim,
    confidence: typeof confidence === "number" ? confidence : 0,
    model: typeof model === "string" ? model : "",
    runs,
  };
}

/** The judgment a card is explained by, read on the copy; ready with null for a card the agent did not word. */
export function useJudgment(judgment: string | null): Read<JudgmentTrace | null> {
  const [state, setState] = useState<{ id: string | null; read: Read<JudgmentTrace | null> }>({ id: null, read: { phase: "loading" } });
  useEffect(() => {
    if (!judgment) return;
    let live = true;
    openYourCopy()
      .then((copy) => copy.run("agent_judgment_trace", { judgment }))
      .then(
        (result) => {
          if (live) setState({ id: judgment, read: { phase: "ready", value: traceOf(result) } });
        },
        (error: unknown) => {
          if (live) setState({ id: judgment, read: { phase: "error", error: error instanceof Error ? error : new Error(String(error)) } });
        },
      );
    return () => {
      live = false;
    };
  }, [judgment]);
  if (!judgment) return { phase: "ready", value: null };
  return state.id === judgment ? state.read : { phase: "loading" };
}

const derived = new WeakMap<ExploreData, { asOf: Date; names: Names }>();

/** Everything Explore draws, from the store: suspends until the Dataset is loaded; the cards follow from the copy. */
export function useExplore(): ExploreState {
  const data = useData(EXPLORE_FIELDS);
  const { inbox: read, retry } = useInbox();
  let base = derived.get(data);
  if (!base) {
    base = { asOf: new Date(data.meta.as_of), names: namesOf(data) };
    derived.set(data, base);
  }
  const items = read.phase === "ready" ? read.value.items : null;
  const all = useMemo(() => (items ?? []).map(findingOf), [items]);
  const needs = useMemo(() => all.filter((f) => needsYou(f.item.card)), [all]);
  const twin = useMemo(() => twinOf(items ?? [], base.asOf), [items, base.asOf]);
  const inbox: Read<readonly TodayItem[]> = read.phase === "ready" ? { phase: "ready", value: read.value.items } : read;
  return { data, asOf: base.asOf, names: base.names, inbox, needs, all, twin, retry };
}
