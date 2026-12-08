import { readFileSync } from "node:fs";

import { beforeEach, describe, expect, it } from "vitest";

import { ContractError, eventHash, parseCommand, type Command, type LedgerEvent, type NoteCommand } from "@/data/contract";
import { bundle, newDb } from "@/test/relate";
import { COPY_LABEL, copyNote, instant, newCommand, type CopyStatus } from "@/data/commands";
import { rowsDigest } from "@/relate/digest";
import { countGraph, Engine, prepareStore, ReadOnlyError } from "@/relate/engine";
import { run, runWire, type Database } from "@/relate/loader";
import { memoryShelf, YourCopy, type CopyRecord, type CopySource, type Shelf, type Store } from "@/relate/opfs";
import type { CatalogQuery, Manifest, Params, Row } from "@/relate/types";
import { searchParams } from "@/lib/search";

import { applyCommand, COMMAND_KINDS, commandEvent, CommandSet, genesisEvent, LEDGER_APPEND, type CommandStatement } from "./commands";

/** The repository root: the fixtures Python writes and checks are read from there. */
const REPO = new URL("../../../", import.meta.url);
const read = (path: string): unknown => JSON.parse(readFileSync(new URL(path, REPO), "utf8"));

const SITE = "qa-doh-campus";
const campus = bundle(SITE);
const statements = (read(`web/public/data/${SITE}/commands.json`) as { commands: CommandStatement[] }).commands;
const commands = new CommandSet(statements);
const context = { schemaVersion: campus.manifest.versions.schema };
const session = read("tests/agent/fixtures/inbox_campus.json") as { commands: Command[]; cards: { id: string; state: string }[] };
const hashes = read("tests/agent/fixtures/hash_parity.json") as {
  events: { payload: Record<string, unknown>; canonical: string; event: LedgerEvent }[];
};

/** A fresh copy of the campus bundle, loaded as the worker loads it. */
function copy(): Database {
  const db = newDb();
  prepareStore(db, campus.manifest.schema, campus.graph, campus.manifest.types);
  return db;
}

function graphCount(db: Database, what: "nodes" | "relationships"): number {
  return countGraph(db)[what];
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

/** Each test below loads the campus graph (about 2 s alone), some twice; leave room for a busy machine. */
const LOADS = { timeout: 120_000 };
const HEAD = "MATCH (e:LedgerEvent) RETURN e.seq AS seq, e.hash AS hash ORDER BY seq DESC LIMIT 1";

describe("applyCommand on your copy", LOADS, () => {
  let db: Database;
  beforeEach(() => {
    db = copy();
  }, LOADS.timeout);

  it("applies each scripted command with its statement and records it in the ledger", async () => {
    // The copy starts with the ledger its bundle was built with; a command's event continues that chain.
    const built = run(db, HEAD).rows[0] as { seq: number; hash: string };
    const results = [];
    for (const command of session.commands) results.push(await applyCommand(db, commands, command, context));
    expect(results.map((r) => r.status)).toEqual(session.commands.map(() => "applied"));
    // A note does not decide a card: the expectation leaves its card as the store had it (the Library station's card is
    // already kept quiet by the expectation the store ships). A withdrawal puts its card back to new.
    const before = session.cards.find((c) => c.id === byId("cmd-0004").target)?.state ?? null;
    expect(results.map((r) => r.card?.after ?? null)).toEqual(["approved", "approved", "dismissed", before, "new", null]);
    expect(results[0]?.card).toEqual({ id: byId("cmd-0001").target, before: "new", after: "approved" });

    const ledger = run(db, "MATCH (e:LedgerEvent) WHERE e.seq > $seq RETURN e.seq - $seq AS nth, e.kind AS kind, e.subject AS subject ORDER BY nth", { seq: built.seq }).rows;
    expect(ledger).toEqual([
      { nth: 1, kind: "decided", subject: "D-cmd-0001" },
      { nth: 2, kind: "decided", subject: "D-cmd-0002" },
      { nth: 3, kind: "decided", subject: "D-cmd-0003" },
      { nth: 4, kind: "feedback_added", subject: "F-cmd-0004" },
      { nth: 5, kind: "decided", subject: "D-cmd-0005" },
      { nth: 6, kind: "feedback_retracted", subject: "F-cmd-0004" },
    ]);
    // The hash chain holds: each event names the hash before it, and the hash is the event's own.
    let prev = built.hash;
    for (const result of results) {
      if (result.status !== "applied" || !result.event) throw new Error("not applied");
      const { hash, ...body } = result.event;
      expect(await eventHash(body)).toBe(hash);
      expect(result.event.prev_hash).toBe(prev);
      prev = hash;
    }
  });

  it("starts a chain with its genesis where the copy has no ledger", async () => {
    run(db, "MATCH (e:LedgerEvent) DETACH DELETE e");
    const first = await applyCommand(db, commands, byId("cmd-0001"), context);
    expect(first.status).toBe("applied");
    const ledger = run(db, "MATCH (e:LedgerEvent) RETURN e.seq AS seq, e.kind AS kind, e.subject AS subject, e.prev_hash AS prev ORDER BY seq").rows;
    expect(ledger.map(({ seq, kind, subject }) => ({ seq, kind, subject }))).toEqual([
      { seq: 0, kind: "genesis", subject: "QA-DOH" },
      { seq: 1, kind: "decided", subject: "D-cmd-0001" },
    ]);
    expect(ledger[0]?.prev).toBe("sha256:" + "0".repeat(64));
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

const catalogue = (read(`web/public/data/${SITE}/catalog.json`) as { queries: CatalogQuery[] }).queries;
const find = (id: string): string => {
  const statement = catalogue.find((q) => q.id === id)?.statement;
  if (!statement) throw new Error(id);
  return statement;
};
const withMemory = { ...context, inForce: find("agent_feedback_in_force") };

describe("parity with Python", LOADS, () => {
  /** Written by scripts/command_parity.py from Python applying the same commands to a copy of the store. */
  const parity = read("tests/agent/fixtures/command_parity.json") as {
    commands: Command[];
    head: { seq: number; hash: string };
    outcomes: string[];
    events: LedgerEvent[];
    added: { nodes: number; relationships: number };
    reads: Record<string, { query?: string; statement?: string; params?: Params; digest: string }>;
  };
  const LEDGER = "MATCH (e:LedgerEvent) RETURN e {.id, .seq, .kind, .subject, .payload_json, .prev_hash, .hash, at: toString(e.at)} AS e ORDER BY e.seq";

  it("leaves the graph Python leaves: the same outcomes, events, additions and reads", async () => {
    const db = copy();
    // The bundle carries the ledger the store was built with, so both sides append at the same head.
    expect(run(db, HEAD).rows[0]).toEqual(parity.head);
    const [nodes, rels] = [graphCount(db, "nodes"), graphCount(db, "relationships")];
    const outcomes = [];
    for (const command of parity.commands) outcomes.push((await applyCommand(db, commands, command, context)).status);
    expect(outcomes).toEqual(parity.outcomes);
    const appended = run(db, LEDGER).rows.map((r) => r.e as unknown as LedgerEvent).filter((e) => e.seq > parity.head.seq);
    expect(appended).toEqual(parity.events);
    expect({ nodes: graphCount(db, "nodes") - nodes, relationships: graphCount(db, "relationships") - rels }).toEqual(parity.added);

    const digests: Record<string, string> = {};
    for (const [name, read] of Object.entries(parity.reads)) {
      const statement = read.query ? catalogue.find((q) => q.id === read.query)?.statement : read.statement;
      digests[name] = await rowsDigest(runWire(db, statement ?? "", read.params ?? {}).wire);
    }
    expect(digests).toEqual(Object.fromEntries(Object.entries(parity.reads).map(([name, read]) => [name, read.digest])));
  });
});

describe("memory's verdict, parity with Python", LOADS, () => {
  const fixture = read("tests/agent/fixtures/command_parity.json") as {
    /** Each note's provenance: the ledger event it comes FROM, the one it is CLOSED_BY, the notes it SUPERSEDES. */
    links: string;
    memory: {
      name: string;
      commands: Command[];
      steps: { command: string; outcome: string; cards: { id: string; state: string; rank: number; flags: Record<string, unknown>; notes: string[] }[]; links: Row[] }[];
    }[];
  };
  const scenarios = fixture.memory;

  /** The cards memory touched, as Python's script projects `agent_inbox`. */
  function touched(db: Database) {
    const rows = run(db, find("agent_inbox"), { building: null, limit: 500 }).rows as unknown as { id: string; state: string; rank: number; flags: Record<string, unknown>; notes: { id: string }[] }[];
    return rows
      .filter((r) => r.state !== "new" || r.notes.length > 0 || Object.values(r.flags).some(Boolean))
      .map((r) => ({ id: r.id, state: r.state, rank: r.rank, flags: r.flags, notes: r.notes.map((n) => n.id) }));
  }

  it("has the scenarios the product reaches", () => {
    expect(scenarios.length).toBeGreaterThanOrEqual(10);
    const flags = scenarios.flatMap((s) => s.steps.flatMap((step) => step.cards.flatMap((c) => Object.entries(c.flags).filter(([, v]) => v).map(([k]) => k))));
    expect(new Set(flags)).toEqual(new Set(["suppressed_by", "rank_lowered_by", "conflict", "review_due"]));
    const closed = scenarios.flatMap((s) => s.steps.flatMap((step) => step.links.map((l) => l.closed_reason)));
    expect(new Set(closed)).toEqual(new Set([null, "superseded", "retracted"]));
  });

  for (const scenario of scenarios) {
    it(`leaves every card as Python leaves it: ${scenario.name}`, async () => {
      const db = copy();
      for (const [i, command] of scenario.commands.entries()) {
        const step = scenario.steps[i];
        expect((await applyCommand(db, commands, command, withMemory)).status).toBe(step?.outcome);
        expect(touched(db), `after ${command.id}`).toEqual(step?.cards);
        expect(run(db, fixture.links).rows, `links after ${command.id}`).toEqual(step?.links);
      }
    });
  }

  it("does nothing without the statements: a bundle that does not ship them leaves notes unattached", async () => {
    const db = copy();
    const first = scenarios[0]?.commands[0];
    if (!first) throw new Error("no scenario");
    const shipped = touched(db); // the bundle's own quiet card, from a standing note
    await applyCommand(db, commands, first, context);
    expect(touched(db)).toEqual(shipped);
  });
});

describe("memory's provenance and its two clocks on your copy", LOADS, () => {
  const CARD = "C-zone_overcooled_unscheduled:ENG-L1-Z1:20251221T0700";
  const note = (id: string, at: string, more: Partial<NoteCommand> = {}): NoteCommand => ({
    id,
    kind: "expect",
    target: CARD,
    role: "facility-manager",
    at,
    reason: "Exam week: the hall is booked.",
    scope: "zone",
    review_at: "2027-03-01",
    rule_ids: ["zone_overcooled_unscheduled"],
    ...more,
  });
  const PROVENANCE =
    "MATCH (f:Feedback {id: $id}) RETURN COLLECT { MATCH (f)-[:FROM]->(e:LedgerEvent) RETURN e.id AS e } AS source, " +
    "COLLECT { MATCH (f)-[:CLOSED_BY]->(e:LedgerEvent) RETURN e.id AS e } AS closed_by";
  const provenance = (db: Database, id: string) => run(db, PROVENANCE, { id }).rows[0];

  async function applied(db: Database, command: Command): Promise<string> {
    const result = await applyCommand(db, commands, command, withMemory);
    if (result.status !== "applied" || !result.event) throw new Error(`${command.id} was ${result.status}`);
    return result.event.id;
  }

  it("links each note to its event, and the trail walks the chain a quiet card rests on", async () => {
    const db = copy();
    const events = [];
    for (const [i, at] of ["2026-12-03T09:00:00+03:00", "2026-12-03T09:05:00+03:00", "2026-12-03T09:10:00+03:00"].entries()) {
      events.push(await applied(db, note(`web-mem-${String(i + 1)}`, at)));
    }
    expect(provenance(db, "F-web-mem-1")).toEqual({ source: [events[0]], closed_by: [events[1]] });
    expect(provenance(db, "F-web-mem-3")).toEqual({ source: [events[2]], closed_by: [] });

    const [row] = run(db, find("agent_memory_trail"), { card: CARD, limit: 10 }).rows as unknown as {
      state: string;
      effect: string;
      path: { kind: string; id: string; rel: string | null; from: string | null }[];
    }[];
    expect(row).toMatchObject({ state: "suppressed", effect: "suppresses" });
    expect(row?.path.map((h) => `${h.from ?? ""} ${h.rel ?? ""} ${h.kind} ${h.id}`)).toEqual([
      `  InboxItem ${CARD}`,
      `${CARD} suppresses Feedback F-web-mem-3`,
      "F-web-mem-3 ABOUT Zone ENG-L1-Z1",
      "F-web-mem-3 SILENCES Rule zone_overcooled_unscheduled",
      `F-web-mem-3 FROM LedgerEvent ${String(events[2])}`,
      "F-web-mem-3 SUPERSEDES Feedback F-web-mem-2",
      `F-web-mem-2 FROM LedgerEvent ${String(events[1])}`,
      "F-web-mem-2 SUPERSEDES Feedback F-web-mem-1",
      `F-web-mem-1 FROM LedgerEvent ${String(events[0])}`,
    ]);

    const retraction = await applied(db, { id: "web-mem-4", kind: "retract", target: "F-web-mem-3", role: "facility-manager", at: "2026-12-03T09:15:00+03:00", reason: "The booking was cancelled." });
    expect(provenance(db, "F-web-mem-3")).toEqual({ source: [events[2]], closed_by: [retraction] });
    expect(run(db, find("agent_memory_trail"), { card: CARD, limit: 10 }).rows).toEqual([]);
  });

  it("reads the notes in force on both clocks, the times passed as text", async () => {
    const db = copy();
    await applied(db, note("web-mem-1", "2026-12-03T09:00:00+03:00"));
    await applied(db, note("web-mem-2", "2026-12-03T09:05:00+03:00", { valid_to: "2026-12-10T00:00:00+03:00" }));
    const inForce = (at: string, known: string | null) =>
      run(db, find("agent_feedback_in_force"), { subject: CARD, at, known_at: known, limit: 100 }).rows.map((r) => r.feedback);
    expect(inForce("2026-12-04T09:00:00+03:00", null)).toEqual(["F-web-mem-2"]);
    expect(inForce("2026-12-04T09:00:00+03:00", "2026-12-03T09:02:00+03:00")).toEqual(["F-web-mem-1"]);
    expect(inForce("2026-12-04T09:00:00+03:00", "2026-12-03T08:59:00+03:00")).toEqual([]);
    expect(inForce("2026-12-03T08:59:00+03:00", null)).toEqual([]);
    expect(inForce("2026-12-10T00:00:00+03:00", null)).toEqual([]);
  });

  it("refuses a note naming a rule the graph does not hold, which would otherwise silence every rule", async () => {
    const db = copy();
    const graph = counts(db);
    expect(await applyCommand(db, commands, note("web-typo", "2026-12-03T09:00:00+03:00", { rule_ids: ["zone_overcooled_unscheduledd"] }), withMemory)).toMatchObject({
      status: "refused",
      reason: "The graph has no rule zone_overcooled_unscheduledd for the note to silence.",
    });
    expect(counts(db)).toBe(graph);
  });
});

describe("your copy", LOADS, () => {
  const source = (manifest: Manifest = campus.manifest): CopySource => ({ manifest, catalogue, commands: statements, graph: () => Promise.resolve(campus.graph) });
  const newer = { ...campus.manifest, digest: "sha256:" + "1".repeat(64) };

  /** A shelf that keeps the store and its record from one visit to the next, as OPFS does. */
  function disk(): Shelf {
    let store: Store | null = null;
    let record: CopyRecord | null = null;
    return {
      persistent: true,
      fallbackReason: null,
      read: () => Promise.resolve(record),
      write: (next) => {
        record = next;
        return Promise.resolve();
      },
      open: () => Promise.resolve((store ??= newDb())),
      clear: () => {
        store?.free();
        store = null;
        record = null;
        return Promise.resolve();
      },
      close: () => undefined,
    };
  }

  const inbox = async (copy: YourCopy) => (await copy.run("agent_inbox", { building: null, limit: 500 })).digest;

  it("is made from the bundle, then reopened as it was left", async () => {
    const shelf = disk();
    const first = await YourCopy.open(shelf, source());
    expect(first.status()).toMatchObject({ opened: "created", persistent: true, outdated: false, applied: [], base: campus.manifest.digest });
    expect(await first.apply(byId("cmd-0001"))).toMatchObject({ status: "applied" });
    first.close();

    const again = await YourCopy.open(shelf, source());
    expect(again.status()).toMatchObject({ opened: "restored", applied: ["cmd-0001"] });
    const { rows } = await again.run("agent_inbox", { building: null, limit: 500 });
    expect(rows.find((r) => r.id === byId("cmd-0001").target)).toMatchObject({ state: "approved", decision: { id: "D-cmd-0001", command_id: "cmd-0001" } });
  });

  it("keeps a copy that holds decisions when a new bundle version arrives, and says so until reset", async () => {
    const shelf = disk();
    const first = await YourCopy.open(shelf, source());
    const fresh = await inbox(first);
    await first.apply(byId("cmd-0003"));
    first.close();

    const kept = await YourCopy.open(shelf, source(newer));
    expect(kept.status()).toMatchObject({ opened: "kept", outdated: true, base: campus.manifest.digest, bundle: newer.digest, applied: ["cmd-0003"] });
    expect(await inbox(kept)).not.toBe(fresh);

    expect(await kept.reset()).toMatchObject({ opened: "reset", outdated: false, base: newer.digest, applied: [] });
    expect(await inbox(kept)).toBe(fresh);
  });

  it("makes a copy that holds no decision again from a new bundle version", async () => {
    const shelf = disk();
    (await YourCopy.open(shelf, source())).close();
    const replaced = await YourCopy.open(shelf, source(newer));
    expect(replaced.status()).toMatchObject({ opened: "replaced", outdated: false, base: newer.digest, applied: [] });
  });

  it("returns to the bundle on reset", async () => {
    const copy = await YourCopy.open(disk(), source());
    const fresh = await inbox(copy);
    for (const command of session.commands) await copy.apply(command);
    expect(copy.status().applied).toEqual(session.commands.map((c) => c.id));
    expect(await inbox(copy)).not.toBe(fresh);
    await copy.reset();
    expect(await inbox(copy)).toBe(fresh);
    expect(copy.status().applied).toEqual([]);
  });

  /** The first hit for a unit's tag on the copy, or undefined when the copy holds no search entries yet. */
  const firstHit = async (copy: YourCopy) => (await copy.run("agent_search", searchParams("LH-AHU-1", null, 10))).rows[0]?.id;
  const now = (task: () => void) => {
    task();
    return Promise.resolve();
  };

  it("is made without its search entries, which load after it, one statement per turn of the queue", async () => {
    const copy = await YourCopy.open(disk(), source());
    expect(copy.status()).toMatchObject({ opened: "created", entries: false });
    expect(await firstHit(copy)).toBeUndefined();
    let turns = 0;
    await copy.loadLater((task) => {
      turns += 1;
      return now(task);
    });
    expect(turns).toBeGreaterThan(3);
    expect(copy.status().entries).toBe(true);
    expect(await firstHit(copy)).toBe("LH-AHU-1");
    await copy.reset();
    expect(copy.status()).toMatchObject({ opened: "reset", entries: false });
  });

  it("checks a reopened copy against the manifest: one left without its entries gets them, and only them", async () => {
    const shelf = disk();
    const first = await YourCopy.open(shelf, source());
    await first.apply(byId("cmd-0001"));
    // The page closes three statements into the later load: some entries are in, none linked.
    let turns = 0;
    await first.loadLater((task) => {
      if (turns++ < 3) task();
      return Promise.resolve();
    });
    first.close();

    const again = await YourCopy.open(shelf, source());
    expect(again.status()).toMatchObject({ opened: "restored", applied: ["cmd-0001"], entries: false });
    await again.loadLater(now);
    expect(await firstHit(again)).toBe("LH-AHU-1");
    again.close();

    const whole = await YourCopy.open(shelf, source());
    expect(whole.status()).toMatchObject({ opened: "restored", applied: ["cmd-0001"], entries: true });
    await whole.loadLater(() => Promise.reject(new Error("a whole copy loads nothing")));
  });

  it("falls back to memory and says why", async () => {
    newDb().free();
    const copy = await YourCopy.open(memoryShelf("SecurityError: no origin-private file system"), source());
    expect(copy.status()).toMatchObject({ opened: "created", persistent: false, fallbackReason: "SecurityError: no origin-private file system" });
    expect(await copy.apply(byId("cmd-0001"))).toMatchObject({ status: "applied" });
    copy.close();
  });

  it("reads only through the catalogue, and refuses a statement outside it", async () => {
    const copy = await YourCopy.open(disk(), source());
    await expect(copy.run("CREATE (:Site {id: 'X'})", {})).rejects.toThrow(/not in this bundle's catalogue/);
  });
});

describe("the views' API", () => {
  const status: CopyStatus = { dataset: SITE, persistent: true, fallbackReason: null, base: "a", bundle: "a", outdated: false, applied: [], opened: "restored", entries: true };

  it("builds commands the contract accepts, as the role being viewed as", () => {
    const approve = newCommand("approve", "C-x:1", { reason: "Seen on site." }, "ce");
    expect(parseCommand(approve)).toMatchObject({ kind: "approve", target: "C-x:1", role: "chief-engineer", reason: "Seen on site." });
    expect(approve.id).toMatch(/^web-[0-9a-f-]{36}$/);
    expect(parseCommand(newCommand("expect", "C-x:1", { reason: "Exam week.", scope: "building", review_at: "2027-03-01" }, "fm")).role).toBe("facility-manager");
    expect(instant(new Date("2026-12-01T09:00:00.123Z"))).toBe("2026-12-01T09:00:00Z");
  });

  it("says where the copy is kept, and what a new version did", () => {
    expect(COPY_LABEL).toBe("Your copy: not the committed ledger");
    expect(copyNote(status)).toMatch(/^Kept in this browser only/);
    expect(copyNote({ ...status, persistent: false, fallbackReason: "x" })).toMatch(/^Kept in memory only/);
    expect(copyNote({ ...status, outdated: true, applied: ["a", "b"] })).toMatch(/keeps the 2 changes you made here/);
  });
});
