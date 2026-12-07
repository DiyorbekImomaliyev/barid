import { useEffect, useState } from "react";

import { bundleFile } from "@/data/fields/bundle";
import type { Read } from "@/data/fields/today";

/**
 * Ask Barid's recorded answers: the bundle's `sessions.json` (`barid.export.sessions`), read only when the panel opens.
 * Nothing here calls a model. Each answer is a session the agent recorded with the store it read (`SessionRecord`):
 * the question, the model's report and the Diagnosis the harness made of it, every tool call in order with the
 * guard's decision and the digest of what came back, and what the session cost.
 *
 * One reader takes record formats 1 and 2: they share a shape, and format 2 differs only in the catalogue listing the
 * model was shown. A record that adds a time or a cost to each call (`ms`, `cost_usd`) has them shown beside the call;
 * one without shows the session's totals only. Swapping the recordings is a data change.
 */

export const SESSIONS_FILE = "sessions.json";
const FILE_FORMAT = "barid-sessions/1";
const RECORD_FORMATS = [1, 2];

/** What a call did, in the panel's words; `name` keeps the tool as the model called it. */
export type StepKind = "listing" | "query" | "explore" | "estimate" | "search" | "schema" | "other";

const KINDS: Readonly<Record<string, StepKind>> = {
  mcp__barid__list_queries: "listing",
  mcp__relate__read_cypher: "query",
  mcp__barid__estimate_saving: "estimate",
  mcp__barid__search: "search",
  mcp__relate__get_schema: "schema",
  mcp__barid__get_enhanced_schema: "schema",
};

export interface Step {
  n: number;
  kind: StepKind;
  /** The tool without its server prefix: "read_cypher". */
  name: string;
  decision: "allow" | "deny";
  /** The guard's reason, as it wrote it. */
  reason: string;
  /** The catalogue query run, or null for a tool of Barid's own or a free statement. */
  query: string | null;
  params: Readonly<Record<string, unknown>> | null;
  /** A free read-only statement (Explore mode only). */
  statement: string | null;
  input: Readonly<Record<string, unknown>>;
  rows: number | null;
  digest: string | null;
  error: string | null;
  /** Ids listed by `list_queries`. */
  listing: readonly string[] | null;
  /** The call's own time and cost, when the record carries them. */
  ms: number | null;
  costUsd: number | null;
}

export interface AnswerFinding {
  /** The ledger's id for this finding's judgment: an inbox card it explains names it. */
  judgment: string | null;
  claim: string;
  faults: readonly string[];
  entities: readonly string[];
  /** The calls (`Step.n`) whose rows back it. */
  evidence: readonly number[];
  action: string;
  confidence: number;
  severity: string | null;
}

export interface Usage {
  costUsd: number | null;
  durationMs: number;
  inputTokens: number;
  outputTokens: number;
  cacheReadTokens: number;
  cacheWriteTokens: number;
  turns: number;
}

export interface RecordedAnswer {
  id: string;
  format: number;
  question: string;
  model: string;
  /** When the session was recorded. */
  recordedAt: Date;
  /** The store it read, as recorded ("stores/qa-doh-campus-2025.rl"). */
  store: string;
  /** The last day of data in that store (YYYY-MM-DD): the day the answer is as of. */
  asOf: string | null;
  /** The report's summary as the model wrote it, else the Diagnosis's. */
  summary: string;
  building: string | null;
  findings: readonly AnswerFinding[];
  openQuestions: readonly string[];
  steps: readonly Step[];
  usage: Usage;
  stopReason: string | null;
  explore: boolean;
}

type Json = Record<string, unknown>;

function record(value: unknown, what: string): Json {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw new Error(`${what} is not a map`);
  return value as Json;
}

function list(value: unknown, what: string): unknown[] {
  if (!Array.isArray(value)) throw new Error(`${what} is not a list`);
  return value;
}

function text(value: unknown, what: string): string {
  if (typeof value !== "string") throw new Error(`${what} is not text`);
  return value;
}

const optText = (value: unknown): string | null => (typeof value === "string" ? value : null);
const optNumber = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);
const count = (value: unknown): number => optNumber(value) ?? 0;
const texts = (value: unknown): string[] => (Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []);
const map = (value: unknown): Json | null => (value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Json) : null);

function stepOf(value: unknown): Step {
  const c = record(value, "a tool call");
  const tool = text(c.tool, "a call's tool");
  const decision = c.decision === "deny" ? "deny" : "allow";
  const statement = optText(c.statement);
  const kind = KINDS[tool] ?? "other";
  return {
    n: count(c.n),
    kind: kind === "query" && statement !== null ? "explore" : kind,
    name: tool.replace(/^mcp__[a-z]+__/, ""),
    decision,
    reason: optText(c.reason) ?? "",
    query: optText(c.query_id),
    params: map(c.params),
    statement,
    input: map(c.input) ?? {},
    rows: optNumber(c.row_count),
    digest: optText(c.digest),
    error: optText(c.error),
    listing: Array.isArray(c.listing) ? texts(c.listing) : null,
    ms: optNumber(c.ms),
    costUsd: optNumber(c.cost_usd),
  };
}

function usageOf(value: unknown): Usage {
  const u = map(value) ?? {};
  return {
    costUsd: optNumber(u.cost_usd),
    durationMs: count(u.duration_ms),
    inputTokens: count(u.input_tokens),
    outputTokens: count(u.output_tokens),
    cacheReadTokens: count(u.cache_read_tokens),
    cacheWriteTokens: count(u.cache_creation_tokens),
    turns: count(u.num_turns),
  };
}

/** One shipped session: the record as saved, and the ledger's judgment ids for its Diagnosis's findings. */
export function answerOf(value: unknown): RecordedAnswer {
  const entry = record(value, "a recorded session");
  const r = record(entry.record, "a session record");
  const id = text(r.id, "a session's id");
  const format = optNumber(r.format) ?? 1;
  if (!RECORD_FORMATS.includes(format)) throw new Error(`session ${id} is a format ${String(format)} recording; Barid reads formats 1 and 2`);
  const judgments = texts(entry.judgments);
  const diagnosis = record(r.diagnosis, `the diagnosis of ${id}`);
  const report = map(r.report);
  const recordedAt = new Date(text(r.created_at, `when ${id} was recorded`));
  if (Number.isNaN(recordedAt.getTime())) throw new Error(`session ${id} has no valid recording time`);
  return {
    id,
    format,
    question: text(r.question, `the question of ${id}`),
    model: text(r.model, `the model of ${id}`),
    recordedAt,
    store: text(r.store, `the store of ${id}`),
    asOf: optText(r.as_of),
    summary: optText(report?.summary) ?? text(diagnosis.summary, `the summary of ${id}`),
    building: optText(diagnosis.building),
    findings: list(diagnosis.findings, `the findings of ${id}`).map((f, i): AnswerFinding => {
      const finding = record(f, `finding ${String(i)} of ${id}`);
      return {
        judgment: judgments[i] ?? null,
        claim: text(finding.claim, `the claim of finding ${String(i)} of ${id}`),
        faults: texts(finding.fault_ids),
        entities: texts(finding.entity_ids),
        evidence: (Array.isArray(finding.evidence) ? finding.evidence : []).flatMap((e) => {
          const call = optNumber(map(e)?.call);
          return call === null ? [] : [call];
        }),
        action: optText(finding.recommended_action) ?? "",
        confidence: count(finding.confidence),
        severity: optText(finding.severity_level),
      };
    }),
    openQuestions: texts(diagnosis.open_questions),
    steps: list(r.tool_calls, `the tool calls of ${id}`).map(stepOf),
    usage: usageOf(r.usage),
    stopReason: optText(r.stop_reason),
    explore: r.explore === true,
  };
}

/** `sessions.json`: every recorded answer, in the file's order (newest recording first). */
export function answersOf(json: unknown): RecordedAnswer[] {
  const file = record(json, SESSIONS_FILE);
  if (file.format !== FILE_FORMAT) throw new Error(`${SESSIONS_FILE} is ${String(file.format)}, not ${FILE_FORMAT}`);
  return list(file.sessions, `${SESSIONS_FILE} sessions`).map(answerOf);
}

// --- What the panel says about an answer ------------------------------------------------------------------------

/** A first sentence this short ("Yes.", "Only partly.") is a reply, not an answer: the next sentence joins it. */
const REPLY_WORDS = 3;

/**
 * The answer's first sentence: the one bold line the panel opens on, which must stand alone. A bare reply ("Yes.")
 * takes the sentence after it, so the line says what the reply is about.
 */
export function leadOf(answer: Pick<RecordedAnswer, "summary">): string {
  const text = answer.summary.trim();
  const sentence = /^(.+?[.!?])(?=\s|$)/s;
  const first = sentence.exec(text)?.[1];
  if (!first) return text;
  if (first.split(/\s+/).length > REPLY_WORDS) return first;
  const next = sentence.exec(text.slice(first.length).trimStart())?.[1];
  return next ? `${first} ${next}` : first;
}

/**
 * The checks behind the answer: each allowed catalogue query a finding cites, once, in the order they ran. A free
 * statement a finding cites is shown in the Explore trail instead: the copy runs catalogue queries only.
 */
export function checksOf(answer: Pick<RecordedAnswer, "findings" | "steps">): Step[] {
  const cited = new Set(answer.findings.flatMap((f) => f.evidence));
  return answer.steps.filter((s) => cited.has(s.n) && s.kind === "query" && s.decision === "allow");
}

/**
 * The recorded answer that explains a card: the first whose findings name the card's judgment (the ledger's link) or
 * the card's own finding among their faults. Null when none does.
 */
export function explainedBy(answers: readonly RecordedAnswer[], card: { judgment: string | null; finding: { id: string } }): RecordedAnswer | null {
  return answers.find((a) => a.findings.some((f) => (card.judgment !== null && f.judgment === card.judgment) || f.faults.includes(card.finding.id))) ?? null;
}

/** Queries that ran in the store, for the work line: allowed catalogue or free reads. */
export const ranInStore = (s: Step): boolean => s.decision === "allow" && (s.kind === "query" || s.kind === "explore");

/** Statements Relate ran for the session: its queries, and its searches (one catalogue statement each). */
export const ranInRelate = (s: Step): boolean => ranInStore(s) || (s.decision === "allow" && s.kind === "search" && s.error === null);

/** What the agent's search tool was asked, as the session recorded it; the tool's own defaults fill the rest. */
export interface SearchInput {
  text: string;
  kinds: string[] | null;
  limit: number;
}

export function searchInputOf(step: Pick<Step, "kind" | "input">): SearchInput | null {
  const { text: typed, kinds, limit } = step.input;
  if (step.kind !== "search" || typeof typed !== "string") return null;
  return { text: typed, kinds: Array.isArray(kinds) ? texts(kinds) : null, limit: typeof limit === "number" && Number.isInteger(limit) ? limit : 10 };
}

/**
 * What each free statement was in an Explore session: the model's own query, one Relate's plan check refused, or the
 * repair of a refused one (the guard allows one repair). Keyed by `Step.n`.
 */
export type ExploreRole = "written" | "refused" | "repaired";

export function exploreRoles(steps: readonly Step[]): Map<number, ExploreRole> {
  const roles = new Map<number, ExploreRole>();
  let last: ExploreRole | null = null;
  for (const s of steps) {
    if (s.kind !== "explore") continue;
    const role: ExploreRole = s.decision === "deny" ? "refused" : last === "refused" ? "repaired" : "written";
    roles.set(s.n, role);
    last = role;
  }
  return roles;
}

/** The model as people say it: "claude-opus-5-5" -> "Claude Opus 5.5". */
export function modelName(model: string): string {
  const m = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2})(?!\d))?/.exec(model);
  if (!m) return model;
  const [, family = "", major = "", minor] = m;
  return `Claude ${family.charAt(0).toUpperCase()}${family.slice(1)} ${major}${minor ? `.${minor}` : ""}`;
}

/** The store's file name without its folder: "qa-doh-campus-2025.rl". */
export const storeName = (store: string): string => store.split("/").at(-1) ?? store;

/**
 * Where a live run of a recorded call stands against the recording: the same rows (the digests agree), different rows
 * because the copy holds later data than the store the answer read, or different rows on the same data.
 */
export type Comparison = "same" | "later" | "different";

export function compareRun(step: Pick<Step, "digest">, live: { digest: string }, answerAsOf: string | null, copyLastDay: string | null): Comparison {
  if (step.digest !== null && step.digest === live.digest) return "same";
  if (answerAsOf && copyLastDay && copyLastDay > answerAsOf) return "later";
  return "different";
}

// --- Reading the file -------------------------------------------------------------------------------------------

const read = new Map<string, Promise<RecordedAnswer[]>>();

/** A site's recorded answers, fetched and checked once per page. */
export function recordedAnswers(site: string): Promise<RecordedAnswer[]> {
  let pending = read.get(site);
  if (!pending) {
    pending = bundleFile(SESSIONS_FILE, site).then(answersOf);
    pending.catch(() => read.delete(site));
    read.set(site, pending);
  }
  return pending;
}

const asError = (error: unknown) => (error instanceof Error ? error : new Error(String(error)));

/** The recorded answers of a site, loaded when the panel first asks for them. */
export function useAnswers(site: string): Read<RecordedAnswer[]> {
  const [state, setState] = useState<{ site: string; read: Read<RecordedAnswer[]> }>({ site, read: { phase: "loading" } });
  useEffect(() => {
    let live = true;
    recordedAnswers(site).then(
      (value) => {
        if (live) setState({ site, read: { phase: "ready", value } });
      },
      (error: unknown) => {
        if (live) setState({ site, read: { phase: "error", error: asError(error) } });
      },
    );
    return () => {
      live = false;
    };
  }, [site]);
  return state.site === site ? state.read : { phase: "loading" };
}
