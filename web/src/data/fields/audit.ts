import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";

import { readCopy, useYourCopy } from "@/data/commands";
import { SITE } from "@/data/fields/bundle";
import { LEDGER_KINDS, type Command } from "@/data/contract";
import { storeTime, type Read } from "@/data/fields/today";
import { forcedStateOf } from "@/data/states";
import { roleOf, type Role } from "@/data/prefs";
import { DataError, unreachableText } from "@/data/source";
import { pluralise } from "@/lib/format";
import type { ChainEvent } from "@/lib/ledger-verify";
import type { Row } from "@/relate/types";

/**
 * Audit's reads, on the visitor's own copy of the graph: the ledger (`web_audit_events`), and what the store holds
 * of how the agent's judgments were graded (`agent_ledger_accuracy`). The rows are shaped here; the view only draws.
 */

/** Far more than a site's chain holds; a chain that reaches it is cut, and the check says it cannot run. */
export const EVENT_LIMIT = 5000;

export type Verb = "approved" | "dismissed" | "withdrawn" | "noted" | "retracted";

export interface AuditCard {
  id: string;
  /** Null where the graph holds no title for it. */
  title: string | null;
  building: string | null;
}

/** One decision or note, worded from its ledger event. */
export interface AuditRow {
  seq: number;
  verb: Verb;
  card: AuditCard | null;
  /** Who decided, as a role's name. */
  by: string;
  at: Date | null;
  /** Why, in the person's words or the dismissal's reason. */
  reason: string | null;
  /** For a withdrawal: the approval it undoes (the ledger subject). */
  undoes: string | null;
  /** For an approval: the withdrawal that undid it. */
  undoneBy: string | null;
  /** The subject the event records, which an undo names. */
  subject: string;
  event: ChainEvent;
}

export interface Grades {
  judgments: number;
  approved: number;
  graded: number;
  verified: number;
  inconclusive: number;
  refuted: number;
}

export interface Audit {
  /** Decisions and notes, newest first. */
  rows: AuditRow[];
  /** The whole chain, oldest first, for the check and the download. */
  chain: ChainEvent[];
  /** The head the store was published with, or null. */
  published: string | null;
  /** The chain reached the limit, so it may hold more than was read. */
  cut: boolean;
  grades: Grades;
}

const text = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

/** The contract's role names, as the "View as" roles. */
const ROLE_OF: Record<string, Role> = { "facility-manager": "fm", "energy-manager": "em", "chief-engineer": "ce", auditor: "auditor" };

export function roleName(role: string | null): string {
  const id = role === null ? undefined : ROLE_OF[role];
  return id ? roleOf(id).name : (role ?? "Not recorded");
}

const REASONS: Record<string, string> = { expected_use: "Expected use", already_fixed: "Already fixed", wrong: "Wrong", not_now: "Not now" };

function payloadOf(event: ChainEvent): Partial<Command> & Record<string, unknown> {
  try {
    const value: unknown = JSON.parse(event.payload_json);
    return value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

const VERB: Partial<Record<ChainEvent["kind"], (p: Record<string, unknown>) => Verb>> = {
  decided: (p) => (p.kind === "approve" ? "approved" : p.kind === "dismiss" ? "dismissed" : "withdrawn"),
  feedback_added: () => "noted",
  feedback_retracted: () => "retracted",
};

function cardOf(row: Row, payload: Record<string, unknown>): AuditCard | null {
  const card = row.card;
  if (card !== null && typeof card === "object" && !Array.isArray(card)) {
    const c = card as Record<string, unknown>;
    if (typeof c.id === "string") return { id: c.id, title: text(c.title), building: text(c.building) };
  }
  const target = text(payload.target);
  return target?.startsWith("C-") ? { id: target, title: null, building: null } : null;
}

/** Why a decision was made: a dismissal's reason code in words, then what the person wrote. */
function reasonOf(row: Row, payload: Record<string, unknown>): string | null {
  const code = typeof payload.reason_code === "string" ? (REASONS[payload.reason_code] ?? null) : null;
  const written = text(row.reason) ?? text(payload.reason);
  return [code, written].filter(Boolean).join(": ") || null;
}

function chainEvent(row: Row): ChainEvent {
  const { id, seq, kind, subject, at, payload, prev_hash: prev, hash } = row;
  if (
    typeof id !== "string" ||
    typeof seq !== "number" ||
    typeof kind !== "string" ||
    !LEDGER_KINDS.includes(kind as ChainEvent["kind"]) ||
    typeof subject !== "string" ||
    typeof at !== "string" ||
    typeof payload !== "string" ||
    typeof prev !== "string" ||
    typeof hash !== "string"
  ) {
    throw new Error("A ledger row is not an event.");
  }
  return { id, seq, kind: kind as ChainEvent["kind"], subject, at, payload_json: payload, prev_hash: prev, hash };
}

/** `web_audit_events` (newest first): the decisions and notes as rows, the whole chain oldest first, and the published head. */
export function auditOf({ rows }: { rows: Row[] }, limit = EVENT_LIMIT): Pick<Audit, "rows" | "chain" | "published" | "cut"> {
  const entries = rows.map((row) => {
    const event = chainEvent(row);
    return { row, event, payload: payloadOf(event) };
  });
  const undone = new Map<string, string>();
  for (const { row, event } of entries) if (event.kind === "decided" && typeof row.undoes === "string") undone.set(row.undoes, event.subject);
  const decisions: AuditRow[] = entries.flatMap(({ row, event, payload }) => {
    const verb = VERB[event.kind]?.(payload);
    if (!verb) return [];
    const role = text(row.role) ?? text(payload.role);
    return [
      {
        seq: event.seq,
        verb,
        card: cardOf(row, payload),
        by: roleName(role),
        at: storeTime(event.at),
        reason: reasonOf(row, payload),
        undoes: typeof row.undoes === "string" ? row.undoes : null,
        undoneBy: verb === "approved" ? (undone.get(event.subject) ?? null) : null,
        subject: event.subject,
        event,
      },
    ];
  });
  return {
    rows: decisions,
    chain: entries.map((e) => e.event).reverse(),
    published: text(rows[0]?.published),
    cut: rows.length >= limit,
  };
}

/** `agent_ledger_accuracy`: how many judgments the store holds, and how many have been graded, summed over models. */
export function gradesOf({ rows }: { rows: Row[] }): Grades {
  const sum = (key: string) => rows.reduce((n, r) => n + (typeof r[key] === "number" ? r[key] : 0), 0);
  return {
    judgments: sum("judgments"),
    approved: sum("approved"),
    graded: sum("graded"),
    verified: sum("verified"),
    inconclusive: sum("inconclusive"),
    refuted: sum("refuted"),
  };
}

/** What the store holds of how the agent's judgments were graded: one line, from its counts. */
export function gradesLine(g: Grades): string {
  const judgments = pluralise(g.judgments, "judgment");
  if (g.judgments === 0) return "Barid holds no judgments yet.";
  if (g.graded === 0) return `Nothing is graded yet. Barid holds ${judgments}, ${String(g.approved)} approved; one is graded once the fix it led to has been measured.`;
  return `${String(g.graded)} of ${judgments} graded: ${String(g.verified)} verified, ${String(g.inconclusive)} inconclusive, ${String(g.refuted)} refuted.`;
}

const asError = (error: unknown) => (error instanceof Error ? error : new Error(String(error)));

/** The ledger event that recorded a decision (its subject is the decision's id), read from the site's copy; null if none. */
export async function decisionEvent(site: string, decision: string): Promise<ChainEvent | null> {
  const copy = await readCopy(site);
  const { chain } = auditOf(await copy.run("web_audit_events", { limit: EVENT_LIMIT }));
  return chain.find((e) => e.kind === "decided" && e.subject === decision) ?? null;
}

/** Audit's reads on the visitor's copy of the site, again after every decision and reset. Opens the copy on first use. */
export function useAudit(site: string = SITE): Read<Audit> {
  const forcedState = forcedStateOf(useSearchParams()[0]);
  const { phase, readable, status, decisions, error } = useYourCopy(site);
  const [read, setRead] = useState<Read<Audit>>({ phase: "loading" });
  useEffect(() => {
    if (!readable) return;
    let live = true;
    readCopy(site)
      .then((copy) => Promise.all([copy.run("web_audit_events", { limit: EVENT_LIMIT }), copy.run("agent_ledger_accuracy", { model: null })]))
      .then(
        ([events, grades]) => {
          if (live) setRead({ phase: "ready", value: { ...auditOf(events), grades: gradesOf(grades) } });
        },
        (failure: unknown) => {
          if (live) setRead({ phase: "error", error: asError(failure) });
        },
      );
    return () => {
      live = false;
    };
  }, [site, phase, readable, status, decisions, error]);
  if (phase === "failed" && error) return { phase: "error", error };
  if (forcedState === "loading") return { phase: "loading" };
  if (forcedState === "error") return { phase: "error", error: new DataError("unreachable", unreachableText()) };
  if (forcedState === "empty" && read.phase === "ready") return { phase: "ready", value: { ...read.value, rows: [] } };
  return read;
}
