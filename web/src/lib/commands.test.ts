import { readFileSync } from "node:fs";

import { beforeEach, describe, expect, it } from "vitest";

import { ContractError, eventHash, parseCommand, type Command, type LedgerEvent } from "@/data/contract";
import { bundle, newDb } from "@/test/relate";
import { Engine, prepareStore, ReadOnlyError } from "@/relate/engine";
import { run, type Database } from "@/relate/loader";

import { applyCommand, COMMAND_KINDS, commandEvent, CommandSet, genesisEvent, LEDGER_APPEND, type CommandStatement } from "./commands";

/** The repository root: the fixtures Python writes and checks are read from there. */
const REPO = new URL("../../../", import.meta.url);
const read = (path: string): unknown => JSON.parse(readFileSync(new URL(path, REPO), "utf8"));

const SITE = "qa-doh-campus";
const campus = bundle(SITE);
const statements = (read(`web/public/data/${SITE}/commands.json`) as { commands: CommandStatement[] }).commands;
const commands = new CommandSet(statements);
const context = { schemaVersion: campus.manifest.versions.schema };
const session = read("tests/agent/fixtures/inbox_campus.json") as { commands: Command[] };
const hashes = read("tests/agent/fixtures/hash_parity.json") as {
  events: { payload: Record<string, unknown>; canonical: string; event: LedgerEvent }[];
};

/** A fresh copy of the campus bundle, loaded as the worker loads it. */
function copy(): Database {
  const db = newDb();
  prepareStore(db, campus.manifest.schema, campus.graph, campus.manifest.types);
  return db;
}

function counts(db: Database): string {
  return JSON.stringify(run(db, "MATCH (n) WITH count(n) AS n OPTIONAL MATCH ()-[r]->() RETURN n, count(r) AS r").rows[0]);
}

const byId = (id: string): Command => {
  const command = session.commands.find((c) => c.id === id);
  if (!command) throw new Error(id);
  return command;
};

describe("the bundle's command statements", () => {
  it("name one statement for each command kind, and the ledger append", () => {
    expect(COMMAND_KINDS.map((k) => commands.statementFor(k).id).sort()).toEqual(
      ["command_approve", "command_dismiss", "command_feedback", "command_feedback", "command_feedback", "command_retract", "command_withdraw"].sort(),
    );
    expect(commands.ledger.id).toBe(LEDGER_APPEND);
    expect(statements.map((s) => s.id)).not.toContain("card_upsert");
  });

  it("refuse a set that misses a kind or the ledger", () => {
    expect(() => new CommandSet(statements.filter((s) => s.id !== "command_retract"))).toThrow(/retract/);
    expect(() => new CommandSet(statements.filter((s) => s.id !== LEDGER_APPEND))).toThrow(/ledger_append/);
  });
});

describe("the ledger hash", () => {
  it("reproduces every event of hash_parity.json, built the way the copy builds it", async () => {
    const [genesis, ...rest] = hashes.events;
    expect(genesis?.event.kind).toBe("genesis");
    const site = String(genesis?.payload.site);
    const built = genesisEvent(site, String(genesis?.payload.schema_version), String(genesis?.event.at));
    expect({ ...built, hash: await eventHash(built) }).toEqual(genesis?.event);
    for (const { payload, canonical, event } of rest) {
      const { hash, ...body } = event;
      if (event.kind !== "card_created") {
        // Each command's event is rebuilt from the command alone: kind, subject, time and payload.
        expect(commandEvent(parseCommand(payload), site, event.seq, event.prev_hash)).toEqual(body);
      }
      expect(JSON.stringify(body)).not.toBe(canonical);
      expect(await eventHash(body)).toBe(hash);
    }
  });
});

describe("applyCommand on your copy", () => {
  let db: Database;
  beforeEach(() => {
    db = copy();
  });

  it("applies each scripted command with its statement and records it in the ledger", async () => {
    const results = [];
    for (const command of session.commands) results.push(await applyCommand(db, commands, command, context));
    expect(results.map((r) => r.status)).toEqual(session.commands.map(() => "applied"));
    expect(results.map((r) => r.card?.after ?? null)).toEqual(["approved", "approved", "dismissed", "new", "withdrawn", null]);
    expect(results[0]?.card).toEqual({ id: byId("cmd-0001").target, before: "new", after: "approved" });

    const ledger = run(db, "MATCH (e:LedgerEvent) RETURN e.seq AS seq, e.kind AS kind, e.subject AS subject ORDER BY seq").rows;
    expect(ledger).toEqual([
      { seq: 0, kind: "genesis", subject: "QA-DOH" },
      { seq: 1, kind: "decided", subject: "D-cmd-0001" },
      { seq: 2, kind: "decided", subject: "D-cmd-0002" },
      { seq: 3, kind: "decided", subject: "D-cmd-0003" },
      { seq: 4, kind: "feedback_added", subject: "F-cmd-0004" },
      { seq: 5, kind: "decided", subject: "D-cmd-0005" },
      { seq: 6, kind: "feedback_retracted", subject: "F-cmd-0004" },
    ]);
    // The hash chain holds: each event names the hash before it, and the hash is the event's own.
    let prev = "sha256:" + "0".repeat(64);
    for (const result of results) {
      if (result.status !== "applied" || !result.event) throw new Error("not applied");
      const { hash, ...body } = result.event;
      expect(await eventHash(body)).toBe(hash);
      if (result.event.seq > 1) expect(result.event.prev_hash).toBe(prev);
      prev = hash;
    }
  });

  it("replays a command without a second write or event", async () => {
    const first = await applyCommand(db, commands, byId("cmd-0001"), context);
    const graph = counts(db);
    const again = await applyCommand(db, commands, byId("cmd-0001"), context);
    expect(again.status).toBe("replayed");
    expect(again.status === "replayed" && again.event).toEqual(first.status === "applied" && first.event);
    expect(again.status === "replayed" && again.writes).toEqual({});
    expect(counts(db)).toBe(graph);
  });

  it("refuses what the card's state does not allow, and writes nothing", async () => {
    await applyCommand(db, commands, byId("cmd-0003"), context);
    const graph = counts(db);
    const approve = { ...byId("cmd-0001"), id: "cmd-late", target: byId("cmd-0003").target };
    expect(await applyCommand(db, commands, approve, context)).toMatchObject({
      status: "refused",
      reason: "Only a new or suppressed card can be approved; this one is dismissed.",
      card: { before: "dismissed", after: "dismissed" },
    });
    const undo: Command = { id: "cmd-undo", kind: "withdraw", target: byId("cmd-0001").target, role: "facility-manager", at: "2026-12-03T10:00:00+03:00", reason: "x" };
    expect(await applyCommand(db, commands, undo, context)).toMatchObject({ status: "refused", reason: "Only an approved card can be undone; this one is new." });
    const reused = { ...byId("cmd-0003"), target: byId("cmd-0001").target };
    expect(await applyCommand(db, commands, reused, context)).toMatchObject({ status: "refused", reason: "The command id cmd-0003 was already used by a different command." });
    expect(await applyCommand(db, commands, { ...undo, target: "C-nothing" }, context)).toMatchObject({ status: "refused", reason: "There is no card C-nothing in your copy." });
    expect(counts(db)).toBe(graph);
  });

  it("refuses a command the contract rejects before it reaches the graph", async () => {
    const graph = counts(db);
    await expect(applyCommand(db, commands, { ...byId("cmd-0003"), reason_code: "because" }, context)).rejects.toThrow(ContractError);
    // Parameters are bound, never spliced: a target written as Cypher is only an id no card has.
    const injection = { ...byId("cmd-0001"), target: "C-x'})MATCH(n)DETACH/**/DELETE(n)//" };
    expect(await applyCommand(db, commands, injection, context)).toMatchObject({ status: "refused", card: { before: null } });
    await expect(applyCommand(db, commands, { kind: "query", statement: "CREATE (:Site {id: 'X'})" }, context)).rejects.toThrow(ContractError);
    expect(counts(db)).toBe(graph);
  });

  it("leaves free text read-only on the copy: a write is still refused", () => {
    const engine = new Engine(db, "memory");
    const graph = counts(db);
    for (const statement of ["CREATE (:Site {id: 'X'})", "MATCH (c:InboxItem) SET c.state = 'approved'", "MATCH (n) DETACH DELETE n"]) {
      expect(() => engine.query(statement)).toThrow(ReadOnlyError);
    }
    expect(counts(db)).toBe(graph);
  });
});
