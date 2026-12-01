/**
 * "Your copy" in a real browser: a command applied to the copy is still there after a reload, and a reset takes it
 * away; a new bundle version keeps a copy that holds decisions and says so. Each visit drives the copy through the
 * built worker client, as the views' API does, and reads the inbox back from the copy.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

const ASSETS = fileURLToPath(new URL("../dist/assets/", import.meta.url));
/** The built chunk that exports the worker client. */
const CLIENT = readdirSync(ASSETS).find((f) => f.endsWith(".js") && readFileSync(join(ASSETS, f), "utf8").includes(" as RelateClient}"));
const MANIFEST = "**/data/qa-doh-campus/manifest.json";

/** A screen that does not open the copy itself (Today and Review do), so each visit's client holds it alone. */
const PAGE = "/settings";

type Step = { do: "apply"; command: Record<string, unknown> } | { do: "reset" };

interface Visit {
  status: { persistent: boolean; opened: string; outdated: boolean; applied: string[]; base: string; bundle: string; fallbackReason: string | null };
  results: { status: string }[];
  cards: { id: string; state: string; decision: string | null }[];
}

/** One visit: open the copy, take the steps in order, then read the inbox from the copy. */
async function visit(page: Page, steps: Step[] = []): Promise<Visit> {
  expect(CLIENT, "the build has the worker client").toBeTruthy();
  return page.evaluate(
    async ({ chunk, steps }) => {
      interface Client {
        openCopy(manifest: unknown, base: string, onProgress: () => void): Promise<Visit["status"]>;
        applyToCopy(command: unknown): Promise<{ result: { status: string }; status: Visit["status"] }>;
        resetCopy(onProgress: () => void): Promise<Visit["status"]>;
        runOnCopy(query: string, params: unknown): Promise<{ rows: { id: string; state: string; decision: { command_id: string } | null }[] }>;
        dispose(): void;
      }
      const { RelateClient } = (await import(new URL(`assets/${chunk}`, document.baseURI).href)) as { RelateClient: new () => Client };
      const base = new URL("data/qa-doh-campus/", document.baseURI).href;
      const manifest: unknown = await (await fetch(new URL("manifest.json", base))).json();
      const client = new RelateClient();
      try {
        let status = await client.openCopy(manifest, base, () => undefined);
        const results: { status: string }[] = [];
        for (const step of steps) {
          if (step.do === "reset") status = await client.resetCopy(() => undefined);
          else {
            const applied = await client.applyToCopy(step.command);
            results.push(applied.result);
            status = applied.status;
          }
        }
        const { rows } = await client.runOnCopy("agent_inbox", { building: null, limit: 500 });
        return { status, results, cards: rows.map((r) => ({ id: r.id, state: r.state, decision: r.decision?.command_id ?? null })) };
      } finally {
        client.dispose();
      }
    },
    { chunk: CLIENT ?? "", steps },
  );
}

const approve = (target: string, id: string) => ({ do: "apply" as const, command: { id, kind: "approve", target, role: "facility-manager", at: "2026-12-01T09:00:00Z" } });
const card = (v: Visit, id: string) => v.cards.find((c) => c.id === id);

test("a decision on your copy survives a reload, and a reset takes it away", async ({ page }) => {
  await open(page, PAGE);
  const first = await visit(page);
  expect(first.status).toMatchObject({ persistent: true, opened: "created", applied: [], fallbackReason: null });
  const target = first.cards.find((c) => c.state === "new")?.id ?? "";

  const decided = await visit(page, [approve(target, "e2e-approve-1")]);
  expect(decided.results).toEqual([expect.objectContaining({ status: "applied" })]);
  expect(card(decided, target)).toMatchObject({ state: "approved", decision: "e2e-approve-1" });

  await page.reload();
  const restored = await visit(page);
  expect(restored.status).toMatchObject({ opened: "restored", applied: ["e2e-approve-1"] });
  expect(card(restored, target)).toMatchObject({ state: "approved", decision: "e2e-approve-1" });

  const reset = await visit(page, [{ do: "reset" }]);
  expect(reset.status).toMatchObject({ opened: "reset", applied: [] });
  expect(card(reset, target)).toMatchObject({ state: "new", decision: null });

  await page.reload();
  const after = await visit(page);
  expect(after.status).toMatchObject({ opened: "restored", applied: [] });
  expect(card(after, target)).toMatchObject({ state: "new", decision: null });
});

test("a new bundle version keeps a copy that holds a decision, and says so until reset", async ({ page }) => {
  await open(page, PAGE);
  const first = await visit(page);
  const target = first.cards.find((c) => c.state === "new")?.id ?? "";
  await visit(page, [approve(target, "e2e-approve-2")]);

  // The site's data is published again: same graph, new digest.
  const newer = `sha256:${"1".repeat(64)}`;
  await page.route(MANIFEST, async (route) => {
    const manifest = (await (await route.fetch()).json()) as Record<string, unknown>;
    await route.fulfill({ json: { ...manifest, digest: newer } });
  });
  await page.reload();
  const kept = await visit(page);
  expect(kept.status).toMatchObject({ opened: "kept", outdated: true, base: first.status.base, bundle: newer, applied: ["e2e-approve-2"] });
  expect(card(kept, target)).toMatchObject({ state: "approved", decision: "e2e-approve-2" });

  const reset = await visit(page, [{ do: "reset" }]);
  expect(reset.status).toMatchObject({ opened: "reset", outdated: false, base: newer, applied: [] });
  expect(card(reset, target)).toMatchObject({ decision: null });
});
