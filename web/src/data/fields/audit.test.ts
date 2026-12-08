import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import { verifyChain } from "@/lib/ledger-verify";
import { applyCommand, CommandSet, type CommandStatement } from "@/lib/commands";
import { Catalogue, isQueryId } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import { auditOf, gradesOf, roleName } from "./audit";

const SITE = "qa-doh-campus";
const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/${path}`, import.meta.url)), "utf8"));
const CARD = "C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600";

describe("Audit's fields from the campus copy", () => {
  const campus = bundle(SITE);
  const db = newDb();
  const commands = new CommandSet((json(`data/${SITE}/commands.json`) as { commands: CommandStatement[] }).commands);
  let catalogue: Catalogue;
  const read = async () => auditOf(await catalogue.run("web_audit_events", { limit: 5000 }));

  beforeAll(() => {
    prepareStore(db, campus.manifest.schema, campus.graph, campus.manifest.types);
    catalogue = new Catalogue(new Engine(db, "memory"), (json(`data/${SITE}/catalog.json`) as { queries: CatalogQuery[] }).queries);
  }, 120_000);

  it("reads only catalogue queries", () => {
    expect(isQueryId("web_audit_events")).toBe(true);
    expect(isQueryId("agent_ledger_accuracy")).toBe(true);
  });

  it("lists the decisions and notes the store ships, newest first, and none made on the untouched copy; the chain passes", async () => {
    const audit = await read();
    // The campus store ships people's decisions and notes (`approvals.yaml`): one row each, from its own ledger event.
    const kinds = new Set(["decided", "feedback_added", "feedback_retracted"]);
    expect(audit.rows.length).toBe(audit.chain.filter((e) => kinds.has(e.kind)).length);
    expect(new Set(audit.rows.map((r) => r.verb))).toEqual(new Set(["approved", "noted", "retracted"]));
    expect(audit.rows.map((r) => r.seq)).toEqual([...audit.rows.map((r) => r.seq)].sort((a, b) => b - a));
    for (const r of audit.rows) expect(r.by, r.subject).not.toBe("Not recorded");
    expect(audit.cut).toBe(false);
    expect(audit.chain[0]?.kind).toBe("genesis");
    expect(audit.published).toBe(audit.chain.at(-1)?.hash);
    expect(await verifyChain(audit.chain, audit.published)).toMatchObject({ ok: true, after: 0 });
  });

  it("says the grades the store holds: an approved fix that was measured is graded", async () => {
    const grades = gradesOf(await catalogue.run("agent_ledger_accuracy", { model: null }));
    expect(grades.judgments).toBeGreaterThan(0);
    expect(grades.graded).toBeGreaterThan(0);
    expect(grades.graded).toBeLessThanOrEqual(grades.approved);
    expect(grades.verified + grades.inconclusive + grades.refuted).toBe(grades.graded);
  });

  it("lists an approval, then its undo beside it, newest first, and the chain still passes", async () => {
    const shipped = (await read()).rows.map((r) => r.verb);
    const base = { target: CARD, role: "facility-manager" };
    await applyCommand(db, commands, { ...base, id: "web-a", kind: "approve", at: "2026-12-01T10:00:00Z" }, { schemaVersion: campus.manifest.versions.schema });
    await applyCommand(db, commands, { ...base, id: "web-b", kind: "withdraw", reason: "Wrong unit", at: "2026-12-01T10:05:00Z" }, { schemaVersion: campus.manifest.versions.schema });
    const audit = await read();
    expect(audit.rows.map((r) => r.verb)).toEqual(["withdrawn", "approved", ...shipped]);
    const [undo, approval] = audit.rows;
    expect(undo).toMatchObject({ by: "Facility manager", reason: "Wrong unit", undoes: "D-web-a" });
    expect(undo?.card?.title).toBeTruthy();
    expect(approval).toMatchObject({ undoneBy: "D-web-b", card: { id: CARD } });
    const v = await verifyChain(audit.chain, audit.published);
    expect(v).toMatchObject({ ok: true, after: 2 });
  });

  it("names a role the contract does not know as it was written", () => {
    expect(roleName("auditor")).toBe("Auditor");
    expect(roleName("visitor")).toBe("visitor");
    expect(roleName(null)).toBe("Not recorded");
  });
});
