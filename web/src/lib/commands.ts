/**
 * A person's command (approve, dismiss, withdraw, note, expect, confirm, retract) applied to "your copy" of a site's
 * graph with the statement Python applies it with, and recorded in the copy's ledger.
 *
 * - The statements come from the bundle's `commands.json`, exported from `queries/commands`. A command reaches the
 *   graph only as the statement its kind names, picked by id, with the command's own keys as the parameters (an
 *   absent key is null), as `barid` binds it. Nothing here takes Cypher text from a caller.
 * - Each applied command appends one ledger event through `ledger_append`: `decided`, `feedback_added` or
 *   `feedback_retracted`, its payload the command's canonical JSON and its hash WebCrypto's SHA-256 of the event's
 *   canonical JSON (`eventHash`), so Python's `barid.agent.digest` gives the same hash. A site with no chain yet gets
 *   its genesis first, timed at that first command.
 * - The same statement links a note to its provenance: a note comes FROM the `feedback_added` event of its command,
 *   and a note closed by a retraction or by a newer note is CLOSED_BY that command's event. The copy runs the event
 *   as the next statement after the command's (WASM has no transaction), so the links land with the event.
 * - A command applied again changes nothing and appends nothing ("replayed"). One the card's state does not allow
 *   returns no row and is "refused", with the reason in plain words.
 *
 * It runs in the Relate worker on the copy (`relate/opfs.ts`), and under Node in the tests.
 */
import {
  canonicalJson,
  ContractError,
  DECISION_KINDS,
  eventHash,
  GENESIS_PREV_HASH,
  NOTE_KINDS,
  parseCommand,
  parseLedgerEvent,
  type Command,
  type LedgerEvent,
  type LedgerEventBody,
} from "@/data/contract";
import { refresh } from "@/lib/memory";
import { run, type Database } from "@/relate/loader";
import type { Params, Row } from "@/relate/types";

/** One entry of a bundle's `commands.json`. */
export interface CommandStatement {
  id: string;
  title: string;
  description: string;
  /** Parameter name to its typed description, as the statement's header declares it. */
  params: Record<string, string>;
  statement: string;
  fingerprint: string;
  /** `commands` names the command kinds the statement applies. */
  meta: { commands?: string[] } & Record<string, unknown>;
}

export const LEDGER_APPEND = "ledger_append";
/** Memory's verdict on a card, run after a command that writes or closes a note (`lib/memory.ts`). */
export const CARD_MEMORY = "card_memory";

export const COMMAND_KINDS = [...DECISION_KINDS, ...NOTE_KINDS, "retract"] as const satisfies readonly Command["kind"][];

/** The bundle's command statements: exactly one for each command kind, and the ledger append. */
export class CommandSet {
  readonly ledger: CommandStatement;
  /** Memory's verdict statement; null in a bundle that does not ship it, where notes do not move cards. */
  readonly memory: CommandStatement | null;
  private readonly byKind: ReadonlyMap<string, CommandStatement>;

  constructor(statements: readonly CommandStatement[]) {
    const byKind = new Map<string, CommandStatement>();
    for (const statement of statements) {
      for (const kind of statement.meta.commands ?? []) {
        if (byKind.has(kind)) throw new Error(`Two statements apply the command "${kind}".`);
        byKind.set(kind, statement);
      }
    }
    const missing = COMMAND_KINDS.filter((kind) => !byKind.has(kind));
    if (missing.length) throw new Error(`The bundle has no statement for the command ${missing.join(", ")}.`);
    const ledger = statements.find((s) => s.id === LEDGER_APPEND);
    if (!ledger) throw new Error(`The bundle has no ${LEDGER_APPEND} statement.`);
    this.byKind = byKind;
    this.ledger = ledger;
    this.memory = statements.find((s) => s.id === CARD_MEMORY) ?? null;
  }

  statementFor(kind: Command["kind"]): CommandStatement {
    const statement = this.byKind.get(kind);
    if (!statement) throw new ContractError(`no statement applies the command "${kind}"`);
    return statement;
  }
}

/** A card's state before and after the command; null where there is no such card. */
export interface CardChange {
  id: string;
  before: string | null;
  after: string | null;
}

export interface Applied {
  /** `replayed`: the same command was applied before, and nothing changed. */
  status: "applied" | "replayed";
  command: Command;
  /** The statement's one row: the decision or note, the card and its state (see `queries/commands`). */
  row: Row;
  card: CardChange | null;
  /** The command's ledger event; on a replay, the one it appended the first time, if this copy has it. */
  event: LedgerEvent | null;
  /** The engine's non-zero write counters for the command's statement (the ledger append not included); empty on a replay. */
  writes: Record<string, number>;
}

export interface Refused {
  status: "refused";
  command: Command;
  /** Why, in plain words. */
  reason: string;
  card: CardChange | null;
}

export type ApplyResult = Applied | Refused;

/** What a ledger event records: its kind and the id of its subject. */
export function recorded(command: Command): { kind: LedgerEvent["kind"]; subject: string } {
  switch (command.kind) {
    case "approve":
    case "dismiss":
    case "withdraw":
      return { kind: "decided", subject: `D-${command.id}` };
    case "retract":
      return { kind: "feedback_retracted", subject: command.target };
    default:
      return { kind: "feedback_added", subject: `F-${command.id}` };
  }
}

/** Event 0 of a site's chain: the site and the schema version its graph follows. */
export function genesisEvent(site: string, schemaVersion: string, at: string): LedgerEventBody {
  return {
    id: `E-${site}-0`,
    seq: 0,
    kind: "genesis",
    subject: site,
    at,
    payload_json: canonicalJson({ site, schema_version: schemaVersion }),
    prev_hash: GENESIS_PREV_HASH,
  };
}

/** The event that records a command, linked to the event before it. */
export function commandEvent(command: Command, site: string, seq: number, prevHash: string): LedgerEventBody {
  const { kind, subject } = recorded(command);
  return { id: `E-${site}-${String(seq)}`, seq, kind, subject, at: command.at, payload_json: canonicalJson(command), prev_hash: prevHash };
}

const SITES = "MATCH (s:Site) RETURN s.id AS id ORDER BY id";
const HEAD = "MATCH (e:LedgerEvent) WHERE e.id = $stem + toString(e.seq) RETURN e.seq AS seq, e.hash AS hash ORDER BY e.seq DESC LIMIT 1";
const SINCE =
  "MATCH (e:LedgerEvent) WHERE e.id = $stem + toString(e.seq) AND e.seq > $after AND e.kind <> 'genesis' " +
  "RETURN e.payload_json AS payload ORDER BY e.seq";
const EVENT =
  "MATCH (e:LedgerEvent {subject: $subject, kind: $kind, payload_json: $payload}) " +
  "RETURN e {.id, .seq, .kind, .subject, .payload_json, .prev_hash, .hash, at: toString(e.at)} AS event ORDER BY e.seq LIMIT 1";
const CARD = "MATCH (c:InboxItem {id: $id}) RETURN c.state AS state";
const UNKNOWN_RULES = "UNWIND $ids AS id WITH DISTINCT id WHERE NOT EXISTS { MATCH (:Rule {id: id}) } RETURN id ORDER BY id LIMIT 100";
const DONE = {
  decided: "OPTIONAL MATCH (d:Decision {id: $subject}) RETURN d IS NOT NULL AS done",
  feedback_added: "OPTIONAL MATCH (f:Feedback {id: $subject}) RETURN f IS NOT NULL AS done",
  feedback_retracted: "OPTIONAL MATCH (f:Feedback {id: $subject}) RETURN coalesce(f.closed_by = $id, false) AS done",
} as const;

/** A string column of a row; the statements here return only strings where this is used. */
function text(value: unknown): string {
  if (typeof value !== "string") throw new Error(`Expected text from the graph, got ${JSON.stringify(value)}.`);
  return value;
}

/** The one site whose chain the copy's ledger extends. */
export function siteOf(db: Database): string {
  const sites = run(db, SITES).rows.map((r) => text(r.id));
  if (sites.length !== 1 || !sites[0]) throw new Error(`The ledger needs a graph with one site; this one has ${String(sites.length)}.`);
  return sites[0];
}

/** The site's last ledger event, or null before its genesis. */
export function ledgerHead(db: Database, site: string): { seq: number; hash: string } | null {
  const row = run(db, HEAD, { stem: `E-${site}-` }).rows[0];
  return row ? { seq: Number(row.seq), hash: text(row.hash) } : null;
}

/** The ids of the commands recorded after event `after` (-1: all), oldest first. */
export function commandsSince(db: Database, site: string, after: number): string[] {
  return run(db, SINCE, { stem: `E-${site}-`, after }).rows.map((r) => (JSON.parse(text(r.payload)) as { id: string }).id);
}

/** The statement's parameters, read from the command's own keys; an absent key is null. */
function bind(statement: CommandStatement, values: Readonly<Record<string, unknown>>): Params {
  return Object.fromEntries(Object.keys(statement.params).map((name) => [name, values[name] ?? null]));
}

function cardState(db: Database, id: string): string | null {
  const state = run(db, CARD, { id }).rows[0]?.state;
  return typeof state === "string" ? state : null;
}

function refusal(db: Database, command: Command, before: string | null, reused: boolean): string {
  if (reused) return `The command id ${command.id} was already used by a different command.`;
  if (command.kind === "retract") return `There is no note ${command.target} in force to retract.`;
  if (before === null) return `There is no card ${command.target} in your copy.`;
  switch (command.kind) {
    case "approve":
      return `Only a new or suppressed card can be approved; this one is ${before}.`;
    case "dismiss":
      return `Only a new or suppressed card can be dismissed; this one is ${before}.`;
    case "withdraw":
      return `Only an approved card can be undone; this one is ${before}.`;
    default: {
      if (command.review_at === undefined && command.valid_to === undefined) return "A note needs a review date or an end date.";
      // A note that silenced no rule would silence every rule of its place, so a rule id the graph lacks is refused.
      const unknown = run(db, UNKNOWN_RULES, { ids: command.rule_ids ?? [] }).rows.map((r) => text(r.id));
      if (unknown.length) return `The graph has no rule ${unknown.join(", ")} for the note to silence.`;
      return `The card names no ${command.scope} for the note to be about.`;
    }
  }
}

async function append(db: Database, commands: CommandSet, body: LedgerEventBody): Promise<LedgerEvent> {
  const event = parseLedgerEvent({ ...body, hash: await eventHash(body) });
  if (run(db, commands.ledger.statement, bind(commands.ledger, { ...event })).rows.length !== 1) {
    throw new Error(`The ledger refused event ${event.id}: it does not extend the chain's head.`);
  }
  return event;
}

export interface LedgerContext {
  /** The schema version the genesis records (`manifest.versions.schema`). */
  schemaVersion: string;
  /** The catalogue's `agent_feedback_in_force` statement; with it, a note's command is followed by memory's verdict. */
  inForce?: string;
}

/** A command that writes a note or closes one: memory decides the cards again. */
const touchesNotes = (command: Command): boolean => command.kind === "retract" || (NOTE_KINDS as readonly string[]).includes(command.kind);

/**
 * Validate a command against the contract, apply it with its kind's statement and record it in the ledger.
 * Throws a `ContractError` for a command the contract rejects; a command the graph's state does not allow is
 * returned as refused, with nothing written.
 */
export async function applyCommand(db: Database, commands: CommandSet, input: unknown, context: LedgerContext): Promise<ApplyResult> {
  // A JSON round trip drops keys set to undefined, which the contract and the canonical JSON would refuse.
  const command = parseCommand(JSON.parse(JSON.stringify(input)) as unknown);
  const statement = commands.statementFor(command.kind);
  const { kind, subject } = recorded(command);
  const target = command.target.startsWith("C-") ? command.target : null;
  const before = target === null ? null : cardState(db, target);
  const done = run(db, DONE[kind as keyof typeof DONE], { subject, id: command.id }).rows[0]?.done === true;

  const { rows, stats } = run(db, statement.statement, bind(statement, { ...command }));
  const row = rows[0];
  if (!row) {
    return { status: "refused", command, reason: refusal(db, command, before, done), card: target === null ? null : { id: target, before, after: before } };
  }

  const writes = Object.fromEntries(Object.entries(stats).filter(([, n]) => n > 0));
  // Memory decides the cards from the notes in force as of the command, as the inbox build does in Python.
  if (!done && context.inForce && commands.memory && touchesNotes(command)) {
    refresh(db, { inForce: context.inForce, verdict: commands.memory.statement }, command.at);
  }
  const card = target === null ? null : { id: target, before, after: cardState(db, target) };
  if (done) {
    // The statement set the values it set the first time; the engine counts them, but nothing changed.
    const found = run(db, EVENT, { subject, kind, payload: canonicalJson(command) }).rows[0]?.event;
    return { status: "replayed", command, row, card, event: found ? parseLedgerEvent(found) : null, writes: {} };
  }

  const site = siteOf(db);
  let head = ledgerHead(db, site);
  if (!head) {
    const genesis = await append(db, commands, genesisEvent(site, context.schemaVersion, command.at));
    head = { seq: genesis.seq, hash: genesis.hash };
  }
  const event = await append(db, commands, commandEvent(command, site, head.seq + 1, head.hash));
  return { status: "applied", command, row, card, event, writes };
}
