/**
 * The inbox contract in the browser: the types of an inbox card, a command, a decision record and
 * a ledger event, their runtime validation, and the ledger's hash rule.
 *
 * The JSON Schemas in `queries/contract` are the source of truth, shared with Python. Each spec
 * below mirrors one of them, and `contract.test.ts` fails if a spec and its schema differ in any
 * key, type, enum, pattern or bound, so the types here cannot drift from what Python writes.
 */

export class ContractError extends Error {
  override readonly name = "ContractError";
}

// --- Vocabularies --------------------------------------------------------------------------------

export const CARD_STATES = ["new", "suppressed", "approved", "dismissed", "withdrawn", "verified"] as const;
export const TEXT_SOURCES = ["model", "fallback"] as const;
export const FINDING_KINDS = ["fault", "anomaly", "data_gap"] as const;
export const SEVERITIES = ["low", "medium", "high", "critical"] as const;
export const VALUE_WHATS = ["saving", "excess"] as const;
export const VALUE_BASES = ["measured", "estimate", "none"] as const;
export const DECISION_KINDS = ["approve", "dismiss", "withdraw"] as const;
export const REASON_CODES = ["expected_use", "already_fixed", "wrong", "not_now"] as const;
export const NOTE_KINDS = ["note", "expect", "confirm"] as const;
export const SCOPES = ["site", "building", "zone", "unit"] as const;
/** What a stored note says about its subject (a command's kind `expect` is stored as `expected`). */
export const FEEDBACK_KINDS = ["expected", "false_alarm", "confirm", "note"] as const;
export const CLOSED_REASONS = ["superseded", "retracted"] as const;

/**
 * A work order as a person reads it, the same rule as Python's `shown_work_order`: every one shows
 * the prefix WO-. An agent's proposal keeps its stored id (INT-...), which commands send; only what
 * is printed changes. A card carries this as `work_order_shown`; use it for a work order read
 * elsewhere (an Intervention's id).
 */
export function shownWorkOrder(id: string): string {
  for (const prefix of ["INT-", "WO-"]) if (id.startsWith(prefix)) return `WO-${id.slice(prefix.length)}`;
  return id;
}

/** A card's work order as a person reads it: the card's own printed form, or the stored id with the one prefix. */
export function workOrderOf(card: { work_order: string | null; work_order_shown?: string }): string {
  return card.work_order_shown ?? (card.work_order ? shownWorkOrder(card.work_order) : "");
}
export const FACTS = ["finding", "reason", "value"] as const;
export const LEDGER_KINDS = [
  "genesis",
  "judgment_written",
  "card_created",
  "decided",
  "feedback_added",
  "feedback_retracted",
  "outcome_recorded",
  "graded",
] as const;

export type CardState = (typeof CARD_STATES)[number];
export type ReasonCode = (typeof REASON_CODES)[number];
export type Scope = (typeof SCOPES)[number];

/** Event 0's prev_hash: there is nothing before the genesis. */
export const GENESIS_PREV_HASH = `sha256:${"0".repeat(64)}`;

// --- Types ---------------------------------------------------------------------------------------

export interface CardFinding {
  id: string;
  kind: (typeof FINDING_KINDS)[number];
  status: string;
  rule: string | null;
  rule_title?: string | null;
  severity: (typeof SEVERITIES)[number] | null;
  safety_floor: boolean;
  first_seen: string | null;
  last_seen: string | null;
}

export interface CardWhere {
  place?: string | null;
  site: string | null;
  building: string | null;
  zone: string | null;
  unit: string | null;
  meter: string | null;
  zones: string[];
  /** Guest rooms on a card that groups them (a hotel's card is one per cause); only such a card has the keys below. */
  rooms?: number;
  /** Of those rooms, how many have a finding still open. */
  rooms_open?: number;
  /** Floor ids of its rooms, lowest first. */
  floors?: string[];
  /** A few of its rooms by name, open ones first. */
  room_names?: string[];
  /** Ids of what its rooms share that the card is about; empty when nothing explains them. */
  shared?: string[];
}

/** One rule among a card's findings: a symptom of the card's cause. */
export interface CardSymptom {
  rule: string;
  /** The rule's short phrase, as titles use it. */
  phrase: string | null;
  /** When the first of its findings began. */
  first_seen: string | null;
  /** When any of its findings was last seen. */
  last_seen: string | null;
  /** How many of the card's findings it is. */
  findings: number;
  /** Of them, how many are still open. */
  open: number;
}

/** The value, headline first: `kwh` is plant electricity; money and CO₂ are secondary. */
export interface CardValue {
  what: (typeof VALUE_WHATS)[number];
  /** `measured` only when an M&V outcome with verdict verified backs it. */
  basis: (typeof VALUE_BASES)[number];
  kwh: number | null;
  low: number | null;
  high: number | null;
  qar: number | null;
  tco2: number | null;
  period: string | null;
  simulated: boolean;
  source: string | null;
  verdict: string | null;
  note: string | null;
}

export interface DecisionRecord {
  id: string;
  kind: (typeof DECISION_KINDS)[number];
  role: string;
  at: string;
  command_id: string;
  card: string;
  reason: string | null;
  reason_code: ReasonCode | null;
  work_order: string | null;
  supersedes: string | null;
}

export interface CardFlags {
  suppressed_by: string | null;
  rank_lowered_by: string | null;
  conflict: boolean;
  review_due: boolean;
}

/** A note in force on the card when memory last read it: who said what, when, and until when. */
export interface CardNote {
  id: string;
  kind: (typeof FEEDBACK_KINDS)[number];
  text: string;
  by_role: string;
  scope: Scope;
  about: string;
  recorded_at: string;
  valid_to: string | null;
  review_at: string | null;
  closed_reason: (typeof CLOSED_REASONS)[number] | null;
}

/** A query chip: the catalogue read, with its parameters, whose rows back one fact on the card. */
export interface CardEvidence {
  fact: (typeof FACTS)[number];
  query: string;
  params: Record<string, unknown>;
}

/** One row of the `agent_inbox` catalogue read. */
export interface InboxCard {
  id: string;
  state: CardState;
  rank: number;
  title: string;
  summary: string;
  recommended_action: string;
  text_source: (typeof TEXT_SOURCES)[number];
  judgment: string | null;
  work_order: string;
  /**
   * The work order as a person reads it, with the one prefix every work order shows (WO-). An agent's
   * proposal keeps its stored id (INT-...), which recorded sessions and the ledger name: print this,
   * and send `work_order` in commands. Absent from bundles built before it; the stored id on a card
   * written before it.
   */
  work_order_shown?: string;
  /** One sentence on what approving does. */
  effect_text: string;
  opened_at: string;
  updated_at: string | null;
  finding: CardFinding;
  where: CardWhere;
  /** The cause's symptoms, the card's findings by rule, earliest first; absent from bundles built before it. */
  symptoms?: CardSymptom[];
  value: CardValue;
  decision: DecisionRecord | null;
  flags: CardFlags;
  /** Oldest first; at most ten. */
  notes: CardNote[];
  cost_usd: number | null;
  evidence: CardEvidence[];
}

interface CommandBase {
  id: string;
  target: string;
  role: string;
  at: string;
}

export interface ApproveCommand extends CommandBase {
  kind: "approve";
  reason?: string;
  work_order?: string;
  action?: string;
}

export interface DismissCommand extends CommandBase {
  kind: "dismiss";
  reason_code: ReasonCode;
  reason?: string;
}

export interface WithdrawCommand extends CommandBase {
  kind: "withdraw";
  reason: string;
}

/** A note in force for a period; it needs `valid_to` or `review_at`. */
export interface NoteCommand extends CommandBase {
  kind: (typeof NOTE_KINDS)[number];
  reason: string;
  scope: Scope;
  review_at?: string;
  valid_to?: string;
  rule_ids?: string[];
}

export interface RetractCommand extends CommandBase {
  kind: "retract";
  reason: string;
}

/** One person's action. Its keys are the parameters of the statement that applies it (absent = null). */
export type Command = ApproveCommand | DismissCommand | WithdrawCommand | NoteCommand | RetractCommand;

export interface LedgerEvent {
  id: string;
  seq: number;
  kind: (typeof LEDGER_KINDS)[number];
  subject: string;
  at: string;
  payload_json: string;
  prev_hash: string;
  hash: string;
}

export type LedgerEventBody = Omit<LedgerEvent, "hash">;

// --- Specs: each mirrors a schema in queries/contract ----------------------------------------------

export type Spec =
  | { readonly t: "string"; readonly pattern?: string; readonly minLength?: number; readonly enum?: readonly string[] }
  | { readonly t: "integer"; readonly minimum?: number }
  | { readonly t: "number"; readonly minimum?: number }
  | { readonly t: "boolean" }
  | { readonly t: "array"; readonly items: Spec; readonly minItems?: number; readonly maxItems?: number }
  | {
      readonly t: "object";
      readonly props: Readonly<Record<string, Spec>>;
      readonly optional: readonly string[];
      readonly anyRequired: readonly (readonly string[])[];
    }
  | { readonly t: "map" }
  | { readonly t: "nullable"; readonly of: Spec }
  | { readonly t: "oneOf"; readonly cases: readonly Spec[] };

const ZONED = String.raw`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?(Z|[+-]\d{2}:\d{2})(\[[A-Za-z_]+(/[A-Za-z0-9_+-]+)*\])?$`;
const INSTANT = String.raw`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})$`;
const DATE = String.raw`^\d{4}-\d{2}-\d{2}$`;
const COMMAND_ID = String.raw`^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$`;
const DECISION_ID = String.raw`^D-[A-Za-z0-9][A-Za-z0-9._-]{2,63}$`;
const NOTE_ID = String.raw`^F-[A-Za-z0-9][A-Za-z0-9._-]{2,63}$`;
const CARD_ID = String.raw`^C-\S+$`;
const ROLE = String.raw`^[a-z]+(-[a-z]+)*$`;
const HASH = String.raw`^sha256:[0-9a-f]{64}$`;

interface StringOptions {
  pattern?: string;
  minLength?: number;
  enum?: readonly string[];
}
const str = (options: StringOptions = {}): Spec => ({ t: "string", ...options });
const text: Spec = str({ minLength: 1 });
const int = (minimum: number): Spec => ({ t: "integer", minimum });
const num: Spec = { t: "number" };
const bool: Spec = { t: "boolean" };
const nul = (of: Spec): Spec => ({ t: "nullable", of });
const arr = (items: Spec, bounds: { minItems?: number; maxItems?: number } = {}): Spec => ({ t: "array", items, ...bounds });

/** An object spec whose keys are exactly the keys of `T`: a missing or extra key fails to compile. */
function obj<T>(
  props: { readonly [K in keyof Required<T>]: Spec },
  options: { optional?: readonly (keyof T & string)[]; anyRequired?: readonly (readonly (keyof T & string)[])[] } = {},
): Spec {
  return { t: "object", props, optional: options.optional ?? [], anyRequired: options.anyRequired ?? [] };
}

const DECISION = obj<DecisionRecord>({
  id: str({ pattern: DECISION_ID }),
  kind: str({ enum: DECISION_KINDS }),
  role: str({ pattern: ROLE }),
  at: str({ pattern: ZONED }),
  command_id: str({ pattern: COMMAND_ID }),
  card: str({ pattern: CARD_ID }),
  reason: nul(text),
  reason_code: nul(str({ enum: REASON_CODES })),
  work_order: nul(text),
  supersedes: nul(str({ pattern: DECISION_ID })),
});

const CARD = obj<InboxCard>({
  id: str({ pattern: CARD_ID }),
  state: str({ enum: CARD_STATES }),
  rank: int(1),
  title: text,
  summary: text,
  recommended_action: text,
  text_source: str({ enum: TEXT_SOURCES }),
  judgment: nul(str({ pattern: String.raw`^J-\S+$` })),
  work_order: text,
  work_order_shown: text,
  effect_text: str({ pattern: String.raw`^[^\n]+$` }),
  opened_at: str({ pattern: ZONED }),
  updated_at: nul(str({ pattern: ZONED })),
  finding: obj<CardFinding>({
    id: text,
    kind: str({ enum: FINDING_KINDS }),
    status: text,
    rule: nul(text),
    rule_title: nul(text),
    severity: nul(str({ enum: SEVERITIES })),
    safety_floor: bool,
    first_seen: nul(str({ pattern: ZONED })),
    last_seen: nul(str({ pattern: ZONED })),
  }, { optional: ["rule_title"] }),
  where: obj<CardWhere>({
    place: nul(text),
    site: nul(text),
    building: nul(text),
    zone: nul(text),
    unit: nul(text),
    meter: nul(text),
    zones: arr(text, { maxItems: 2000 }),
    rooms: int(1),
    rooms_open: int(0),
    floors: arr(text, { maxItems: 200 }),
    room_names: arr(text, { maxItems: 5 }),
    shared: arr(text, { maxItems: 200 }),
  }, { optional: ["place", "rooms", "rooms_open", "floors", "room_names", "shared"] }),
  symptoms: arr(
    obj<CardSymptom>({
      rule: text,
      phrase: nul(text),
      first_seen: nul(text),
      last_seen: nul(text),
      findings: int(1),
      open: int(0),
    }),
    { maxItems: 10 },
  ),
  value: obj<CardValue>({
    what: str({ enum: VALUE_WHATS }),
    basis: str({ enum: VALUE_BASES }),
    kwh: nul(num),
    low: nul(num),
    high: nul(num),
    qar: nul(num),
    tco2: nul(num),
    period: nul(text),
    simulated: bool,
    source: nul(text),
    verdict: nul(text),
    note: nul(text),
  }),
  decision: nul(DECISION),
  flags: obj<CardFlags>({ suppressed_by: nul(text), rank_lowered_by: nul(text), conflict: bool, review_due: bool }),
  notes: arr(
    obj<CardNote>({
      id: str({ pattern: "^F-\\S+$" }),
      kind: str({ enum: FEEDBACK_KINDS }),
      text,
      by_role: str({ pattern: ROLE }),
      scope: str({ enum: SCOPES }),
      about: text,
      recorded_at: str({}),
      valid_to: nul(str({})),
      review_at: nul(str({})),
      closed_reason: nul(str({ enum: CLOSED_REASONS })),
    }),
    { maxItems: 10 },
  ),
  cost_usd: nul({ t: "number", minimum: 0 }),
  evidence: arr(obj<CardEvidence>({ fact: str({ enum: FACTS }), query: str({ pattern: "^[a-z][a-z0-9_]*$" }), params: { t: "map" } }), {
    maxItems: 3,
  }),
}, { optional: ["symptoms", "work_order_shown"] });

const base = {
  id: str({ pattern: COMMAND_ID }),
  target: str({ pattern: CARD_ID }),
  role: str({ pattern: ROLE }),
  at: str({ pattern: INSTANT }),
};

const COMMAND: Spec = {
  t: "oneOf",
  cases: [
    obj<ApproveCommand>(
      { ...base, kind: str({ enum: ["approve"] }), reason: text, work_order: text, action: text },
      { optional: ["reason", "work_order", "action"] },
    ),
    obj<DismissCommand>({ ...base, kind: str({ enum: ["dismiss"] }), reason_code: str({ enum: REASON_CODES }), reason: text }, { optional: ["reason"] }),
    obj<WithdrawCommand>({ ...base, kind: str({ enum: ["withdraw"] }), reason: text }),
    obj<NoteCommand>(
      {
        ...base,
        kind: str({ enum: NOTE_KINDS }),
        reason: text,
        scope: str({ enum: SCOPES }),
        review_at: str({ pattern: DATE }),
        valid_to: str({ pattern: INSTANT }),
        rule_ids: arr(text, { minItems: 1 }),
      },
      { optional: ["review_at", "valid_to", "rule_ids"], anyRequired: [["review_at"], ["valid_to"]] },
    ),
    obj<RetractCommand>({ ...base, kind: str({ enum: ["retract"] }), target: str({ pattern: NOTE_ID }), reason: text }),
  ],
};

const LEDGER_EVENT = obj<LedgerEvent>({
  id: str({ pattern: String.raw`^E-\S+-(0|[1-9][0-9]*)$` }),
  seq: int(0),
  kind: str({ enum: LEDGER_KINDS }),
  subject: text,
  at: str({ pattern: INSTANT }),
  payload_json: str({ minLength: 2 }),
  prev_hash: str({ pattern: HASH }),
  hash: str({ pattern: HASH }),
});

/** Keyed by the schema file name in queries/contract. */
export const SPECS = { inbox_card: CARD, command: COMMAND, decision: DECISION, ledger_event: LEDGER_EVENT } as const;

// --- Validation ----------------------------------------------------------------------------------

const patterns = new Map<string, RegExp>();
const regex = (pattern: string): RegExp => {
  let compiled = patterns.get(pattern);
  if (!compiled) {
    compiled = new RegExp(pattern, "u");
    patterns.set(pattern, compiled);
  }
  return compiled;
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** JSON Schema measures a string's length in code points, not UTF-16 units. */
function codePoints(value: string): number {
  return Array.from(value).length;
}

function check(spec: Spec, value: unknown, path: string): void {
  const fail = (what: string): never => {
    throw new ContractError(`${path || "value"}: ${what}`);
  };
  switch (spec.t) {
    case "nullable":
      if (value !== null) check(spec.of, value, path);
      return;
    case "string":
      if (typeof value !== "string") return fail("expected a string");
      if (spec.minLength !== undefined && codePoints(value) < spec.minLength) fail(`shorter than ${String(spec.minLength)}`);
      if (spec.pattern !== undefined && !regex(spec.pattern).test(value)) fail(`does not match ${spec.pattern}`);
      if (spec.enum && !spec.enum.includes(value)) fail(`not one of ${spec.enum.join(", ")}`);
      return;
    case "integer":
    case "number":
      if (typeof value !== "number" || !Number.isFinite(value)) return fail("expected a number");
      if (spec.t === "integer" && !Number.isInteger(value)) fail("expected an integer");
      if (spec.minimum !== undefined && value < spec.minimum) fail(`below ${String(spec.minimum)}`);
      return;
    case "boolean":
      if (typeof value !== "boolean") fail("expected a boolean");
      return;
    case "array":
      if (!Array.isArray(value)) return fail("expected an array");
      if (spec.minItems !== undefined && value.length < spec.minItems) fail(`fewer than ${String(spec.minItems)} items`);
      if (spec.maxItems !== undefined && value.length > spec.maxItems) fail(`more than ${String(spec.maxItems)} items`);
      value.forEach((item, i) => {
        check(spec.items, item, `${path}[${String(i)}]`);
      });
      return;
    case "map":
      if (!isRecord(value)) fail("expected an object");
      return;
    case "object": {
      if (!isRecord(value)) return fail("expected an object");
      for (const key of Object.keys(value)) if (!(key in spec.props)) fail(`unexpected key ${key}`);
      for (const [key, inner] of Object.entries(spec.props)) {
        if (key in value) check(inner, value[key], path ? `${path}.${key}` : key);
        else if (!spec.optional.includes(key)) fail(`missing key ${key}`);
      }
      if (spec.anyRequired.length && !spec.anyRequired.some((keys) => keys.every((key) => key in value)))
        fail(`needs one of ${spec.anyRequired.map((keys) => keys.join(" + ")).join(" or ")}`);
      return;
    }
    case "oneOf": {
      const errors: string[] = [];
      for (const option of spec.cases) {
        try {
          check(option, value, path);
          return;
        } catch (error) {
          errors.push(error instanceof Error ? error.message : String(error));
        }
      }
      fail(`matches no case (${errors.join("; ")})`);
    }
  }
}

// Each parser returns its input, typed, or throws a ContractError naming the first bad key.

export function parseCard(value: unknown): InboxCard {
  check(CARD, value, "");
  return value as InboxCard;
}

export function parseCommand(value: unknown): Command {
  check(COMMAND, value, "");
  return value as Command;
}

export function parseDecision(value: unknown): DecisionRecord {
  check(DECISION, value, "");
  return value as DecisionRecord;
}

export function parseLedgerEvent(value: unknown): LedgerEvent {
  check(LEDGER_EVENT, value, "");
  return value as LedgerEvent;
}

/** The spec as the JSON Schema keywords it stands for, without annotations: what the drift test compares. */
export function toJsonSchema(spec: Spec): Record<string, unknown> {
  switch (spec.t) {
    case "nullable": {
      const inner = toJsonSchema(spec.of);
      const nullable: Record<string, unknown> = { ...inner, type: [inner.type, "null"] };
      if (Array.isArray(inner.enum)) nullable.enum = [...(inner.enum as unknown[]), null];
      return nullable;
    }
    case "string":
      return {
        type: "string",
        ...(spec.minLength !== undefined && { minLength: spec.minLength }),
        ...(spec.pattern !== undefined && { pattern: spec.pattern }),
        ...(spec.enum && { enum: [...spec.enum] }),
      };
    case "integer":
    case "number":
      return { type: spec.t, ...(spec.minimum !== undefined && { minimum: spec.minimum }) };
    case "boolean":
      return { type: "boolean" };
    case "array":
      return {
        type: "array",
        items: toJsonSchema(spec.items),
        ...(spec.minItems !== undefined && { minItems: spec.minItems }),
        ...(spec.maxItems !== undefined && { maxItems: spec.maxItems }),
      };
    case "map":
      return { type: "object" };
    case "object":
      return {
        type: "object",
        properties: Object.fromEntries(Object.entries(spec.props).map(([key, inner]) => [key, toJsonSchema(inner)])),
        required: Object.keys(spec.props).filter((key) => !spec.optional.includes(key)),
        additionalProperties: false,
        ...(spec.anyRequired.length && { anyOf: spec.anyRequired.map((keys) => ({ required: [...keys] })) }),
      };
    case "oneOf":
      return { oneOf: spec.cases.map(toJsonSchema) };
  }
}

// --- The ledger hash -------------------------------------------------------------------------------

/**
 * Canonical JSON, the text a ledger hash covers: keys sorted, no whitespace, non-ASCII written as
 * itself. It accepts only what Python's `json.dumps(sort_keys=True, ensure_ascii=False)` writes the
 * same way: integers (no fractions), ASCII keys, strings, booleans, null, arrays and objects.
 */
export function canonicalJson(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "string") return JSON.stringify(value);
  if (typeof value === "number") {
    if (!Number.isSafeInteger(value)) throw new ContractError(`canonical JSON takes integers only, not ${String(value)}`);
    return String(value);
  }
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (isRecord(value)) {
    const keys = Object.keys(value).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
    for (const key of keys) if (!/^[\x20-\x7e]*$/.test(key)) throw new ContractError(`canonical JSON keys are ASCII, not ${key}`);
    return `{${keys.map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`).join(",")}}`;
  }
  throw new ContractError(`canonical JSON cannot hold a ${typeof value}`);
}

/** `sha256:` + the hex SHA-256 of the event's canonical JSON, as Python's `barid.agent.digest` computes it. */
export async function eventHash(event: LedgerEventBody): Promise<string> {
  const bytes = new TextEncoder().encode(canonicalJson(event));
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return `sha256:${Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}
