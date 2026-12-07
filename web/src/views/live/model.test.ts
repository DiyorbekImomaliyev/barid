import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { parseCard } from "@/data/contract";

import { instantOf, lagWords, newestCards, postedUpTo, recordingOf, viewOf } from "./model";

const RUN = fileURLToPath(new URL("../../../public/data/qa-doh-campus/live-run.json", import.meta.url));

describe("the recorded run in the campus bundle", () => {
  const recording = recordingOf(JSON.parse(readFileSync(RUN, "utf8")));

  it("is a simulated run of the scene, with every card it posted", () => {
    expect(recording.simulated).toBe(true);
    const posted = recording.frames.flatMap((f) => f.posted);
    expect(new Set(recording.cards.map((c) => c.id))).toEqual(new Set(posted));
    for (const id of recording.scene.expect) expect(posted).toContain(id);
  });

  it("gives every posted card as the inbox card contract shapes it", () => {
    for (const card of recording.cards) expect(() => parseCard(card)).not.toThrow();
  });

  it("shows the cards posted so far, newest first", () => {
    const at = recording.frames.findIndex((f) => f.posted.length > 0);
    expect(postedUpTo(recording, at - 1)).toEqual([]);
    const all = postedUpTo(recording, recording.frames.length - 1);
    expect(all.map((c) => c.id)).toEqual(recording.frames.flatMap((f) => f.posted).reverse());
  });

  it("reads a frame as the screen does: instants and counters", () => {
    const last = recording.frames.at(-1);
    if (!last) throw new Error("no frame");
    const view = viewOf(last, 1000);
    expect(view.counts.readings).toBe(recording.messages);
    expect(view.watermark?.toISOString()).toBe(instantOf(last.watermark)?.toISOString());
    expect(view.committedAt).toBe(1000);
  });
});

describe("the live screen's words", () => {
  it("reads a store instant with its zone name", () => {
    expect(instantOf("2026-01-02T06:00:00+03:00[Asia/Qatar]")?.toISOString()).toBe("2026-01-02T03:00:00.000Z");
    expect(instantOf("2026-12-07T11:22:33.5Z")?.toISOString()).toBe("2026-12-07T11:22:33.500Z");
    expect(instantOf(null)).toBeNull();
  });

  it("says a lag in the fewest words", () => {
    expect(lagWords(420)).toBe("0.4 s");
    expect(lagWords(48_000)).toBe("48 s");
    expect(lagWords(180_000)).toBe("3 min");
    expect(lagWords(7_200_000)).toBe("2 h");
  });

  it("orders a live inbox newest first", () => {
    const rows = [
      { id: "a", opened_at: "2026-01-01T08:00:00+03:00[Asia/Qatar]" },
      { id: "b", opened_at: "2026-01-02T01:00:00+03:00[Asia/Qatar]" },
      { id: "c", opened_at: null },
    ];
    expect(newestCards(rows, 2).map((r) => r.id)).toEqual(["b", "a"]);
  });
});
