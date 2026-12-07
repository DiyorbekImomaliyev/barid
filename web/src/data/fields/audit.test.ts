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

  it("lists the one note the store ships with and no decision on the untouched copy; the whole chain passes", async () => {
    const audit = await read();
    // The campus store ships one standing note (an energy manager's expectation on a card, `approvals.yaml`): a
    // record beside the decisions, not a decision.
    expect(audit.rows.map((r) => r.verb)).toEqual(["noted"]);
    expect(audit.rows[0]?.by).toBe("Energy manager");
    expect(audit.cut).toBe(false);
    expect(audit.chain[0]?.kind).toBe("genesis");
    expect(audit.published).toBe(audit.chain.at(-1)?.hash);
    expect(await verifyChain(audit.chain, audit.published)).toMatchObject({ ok: true, after: 0 });
  });

  it("says the grades the store holds, none graded yet", async () => {
    const grades = gradesOf(await catalogue.run("agent_ledger_accuracy", { model: null }));
    expect(grades.judgments).toBeGreaterThan(0);
    expect(grades.graded).toBe(0);
  });

  it("lists an approval, then its undo beside it, newest first, and the chain still passes", async () => {
    const base = { target: CARD, role: "facility-manager" };
    await applyCommand(db, commands, { ...base, id: "web-a", kind: "approve", at: "2026-12-01T10:00:00Z" }, { schemaVersion: campus.manifest.versions.schema });
    await applyCommand(db, commands, { ...base, id: "web-b", kind: "withdraw", reason: "Wrong unit", at: "2026-12-01T10:05:00Z" }, { schemaVersion: campus.manifest.versions.schema });
    const audit = await read();
    expect(audit.rows.map((r) => r.verb)).toEqual(["withdrawn", "approved", "noted"]);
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
