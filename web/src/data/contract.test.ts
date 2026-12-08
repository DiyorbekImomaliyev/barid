import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import {
  CARD_STATES,
  ContractError,
  GENESIS_PREV_HASH,
  SPECS,
  canonicalJson,
  eventHash,
  parseCard,
  parseCommand,
  parseDecision,
  parseLedgerEvent,
  shownWorkOrder,
  toJsonSchema,
  type LedgerEvent,
} from "./contract";

/** The repository root: the schemas and fixtures Python writes and checks are read from there. */
const REPO = new URL("../../../", import.meta.url);
const read = (path: string): unknown => JSON.parse(readFileSync(new URL(path, REPO), "utf8"));

const ANNOTATIONS = new Set(["title", "description", "$schema", "$id"]);

/** A schema's keywords without its annotations, with `required` sorted: what a spec must equal. */
function keywords(schema: unknown): unknown {
  if (Array.isArray(schema)) return schema.map(keywords);
  if (typeof schema !== "object" || schema === null) return schema;
  return Object.fromEntries(
    Object.entries(schema)
      .filter(([key]) => !ANNOTATIONS.has(key))
      .map(([key, value]) => [key, key === "required" ? [...(value as string[])].sort() : keywords(value)]),
  );
}

interface Session {
  cards: unknown[];
  commands: unknown[];
  decisions: unknown[];
  cards_after: unknown[];
}

interface Parity {
  genesis_prev_hash: string;
  events: { payload: unknown; canonical: string; event: LedgerEvent }[];
}

const session = read("tests/agent/fixtures/inbox_campus.json") as Session;
const parity = read("tests/agent/fixtures/hash_parity.json") as Parity;

describe("each spec mirrors its JSON Schema", () => {
  for (const name of Object.keys(SPECS) as (keyof typeof SPECS)[]) {
    it(name, () => {
      expect(keywords(toJsonSchema(SPECS[name]))).toEqual(keywords(read(`queries/contract/${name}.schema.json`)));
    });
  }
});

describe("the campus fixture holds to the contract", () => {
  it("every card, before and after the scripted commands", () => {
    const cards = [...session.cards, ...session.cards_after].map(parseCard);
    expect(cards.length).toBeGreaterThan(session.cards.length);
    // "suppressed": the campus ships a quiet card (a standing note in src/barid/agent/approvals.yaml).
    // A withdrawn approval puts its card back to new.
    // "verified": the store ships measured fixes, so a card whose work order M&V verified reads verified.
    expect(new Set(cards.map((c) => c.state))).toEqual(new Set(["new", "suppressed", "approved", "dismissed", "verified"]));
    expect(cards.every((c) => CARD_STATES.includes(c.state))).toBe(true);
  });

  it("every command and decision", () => {
    expect(session.commands.map(parseCommand).map((c) => c.kind)).toEqual([
      "approve",
      "approve",
      "dismiss",
      "expect",
      "withdraw",
      "retract",
    ]);
    const decisions = session.decisions.map(parseDecision);
    expect(decisions.find((d) => d.kind === "withdraw")?.supersedes).toBe(decisions.find((d) => d.kind === "approve" && d.role === "engineer")?.id);
  });

  it("a card is never measured without a verified outcome, and every value is electricity first", () => {
    for (const card of session.cards.map(parseCard)) {
      expect(card.value.basis === "measured").toBe(card.value.verdict === "verified");
      expect(card.value.kwh === null).toBe(card.value.basis === "none");
      expect(card.effect_text.split("\n")).toHaveLength(1);
    }
  });

  it("every card shows its work order with the one prefix, and its effect names that form", () => {
    for (const card of session.cards.map(parseCard)) {
      // An agent's proposal reads WO-; a card that joins one of the twin's interventions shows its id (I2).
      expect(card.work_order_shown).toMatch(/^(WO-|I\d+$)/);
      expect(card.work_order_shown).toBe(shownWorkOrder(card.work_order));
      expect(card.effect_text).toContain(`work order ${card.work_order_shown}`);
    }
  });

  it("shows an agent's proposal and a new work order with the same prefix", () => {
    expect([shownWorkOrder("INT-e8ced5148a09"), shownWorkOrder("WO-1"), shownWorkOrder("I1")]).toEqual([
      "WO-e8ced5148a09",
      "WO-1",
      "I1",
    ]);
  });

  it("every card lists its cause's symptoms, each rule once, and one card holds several", () => {
    const cards = session.cards.map(parseCard);
    expect(cards.some((c) => (c.symptoms?.length ?? 0) > 1)).toBe(true);
    for (const card of cards) {
      const rules = (card.symptoms ?? []).map((s) => s.rule);
      expect(new Set(rules).size).toBe(rules.length);
      if (card.finding.rule !== null) expect(rules).toContain(card.finding.rule);
    }
  });
});

describe("the hotel fixture holds to the contract", () => {
  const hotel = read("tests/agent/fixtures/inbox_hotel.json") as Pick<Session, "cards" | "commands" | "cards_after">;

  it("every card, and a card that groups rooms says how many and where", () => {
    const cards = [...hotel.cards, ...hotel.cards_after].map(parseCard);
    const grouped = cards.filter((c) => c.where.rooms !== undefined);
    expect(grouped.length).toBeGreaterThan(0);
    for (const card of grouped) {
      expect(card.where.rooms_open).toBeLessThanOrEqual(card.where.rooms ?? 0);
      expect(card.where.room_names?.length).toBeLessThanOrEqual(5);
      expect(card.where.floors?.length).toBeGreaterThan(0);
    }
    expect(cards.filter((c) => c.where.rooms === undefined).every((c) => c.where.shared === undefined)).toBe(true);
    expect(hotel.cards_after.map(parseCard).map((c) => c.state)).toEqual(["approved", "new"]);
  });

  it("refuses a grouped card with a sixth room name", () => {
    const card = hotel.cards.find((c) => (c as { where: { rooms?: number } }).where.rooms !== undefined) as { where: object };
    const where = { ...card.where, room_names: ["Room 1", "Room 2", "Room 3", "Room 4", "Room 5", "Room 6"] };
    expect(() => parseCard({ ...card, where })).toThrow(ContractError);
  });
});

describe("validation refuses what the schemas refuse", () => {
  const card = session.cards[0] as Record<string, unknown>;
  const note = { id: "cmd-1", kind: "note", target: "C-x", role: "engineer", at: "2026-12-03T09:00:00+03:00", reason: "x", scope: "zone" };

  it.each([
    ["an unknown state", { ...card, state: "snoozed" }],
    ["an extra key", { ...card, colour: "red" }],
    ["a missing key", Object.fromEntries(Object.entries(card).filter(([key]) => key !== "value"))],
    ["a fractional rank", { ...card, rank: 1.5 }],
    ["an effect on two lines", { ...card, effect_text: "If you approve, nothing.\nTwo." }],
    ["a symptom with no finding", { ...card, symptoms: [{ rule: "r", phrase: null, first_seen: null, last_seen: null, findings: 0, open: 0 }] }],
  ])("a card with %s", (_, bad) => {
    expect(() => parseCard(bad)).toThrow(ContractError);
  });

  it.each([
    ["a dismissal without a reason code", { id: "cmd-1", kind: "dismiss", target: "C-x", role: "engineer", at: "2026-12-03T09:00:00+03:00" }],
    ["a note without an end or a review date", note],
    ["a person's name for a role", { ...note, review_at: "2027-01-01", role: "Jane Doe" }],
    ["a retraction of a card", { id: "cmd-1", kind: "retract", target: "C-x", role: "engineer", at: "2026-12-03T09:00:00+03:00", reason: "x" }],
    ["a time without an offset", { ...note, review_at: "2027-01-01", at: "2026-12-03T09:00:00" }],
  ])("%s", (_, bad) => {
    expect(() => parseCommand(bad)).toThrow(ContractError);
  });

  it("accepts a note with a review date", () => {
    expect(parseCommand({ ...note, review_at: "2027-01-01" }).kind).toBe("note");
  });
});

describe("the browser hashes a ledger event as Python does", () => {
  it("starts the chain from the all-zero hash", () => {
    expect(parity.genesis_prev_hash).toBe(GENESIS_PREV_HASH);
    expect(parity.events[0]?.event.prev_hash).toBe(GENESIS_PREV_HASH);
  });

  it.each(parity.events.map((entry) => [entry.event.id, entry] as const))("%s", async (_, entry) => {
    const event = parseLedgerEvent(entry.event);
    const { hash, ...body } = event;
    expect(canonicalJson(entry.payload)).toBe(event.payload_json);
    expect(canonicalJson(body)).toBe(entry.canonical);
    expect(await eventHash(body)).toBe(hash);
  });

  it("links each event to the one before", () => {
    parity.events.slice(1).forEach((entry, i) => {
      expect(entry.event.prev_hash).toBe(parity.events[i]?.event.hash);
    });
  });

  it("refuses what Python would write differently", () => {
    expect(() => canonicalJson({ kwh: 1.5 })).toThrow(ContractError);
    expect(() => canonicalJson({ "kWh·": 1 })).toThrow(ContractError);
    expect(canonicalJson({ b: [1, "°C"], a: null })).toBe('{"a":null,"b":[1,"°C"]}');
  });
});
