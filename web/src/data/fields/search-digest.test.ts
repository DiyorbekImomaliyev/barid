import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";

import { canonicalJson, rowsDigest } from "@/relate/digest";
import type { Row } from "@/relate/types";

import { floatColumns, searchDigest } from "./search-digest";

/** Rows as Relate's wire text writes them: a float column with whole values, an integer column, a list. */
const ROWS = String.raw`[{"id":"HTL-AHU-POOL","rrf":0.032787,"words_rank":1,"vector_score":1.0,"served_by":["HTL-POOL"]},{"id":"HTL-POOL","rrf":0.016129,"words_rank":null,"vector_score":0.5,"served_by":[]}]`;
const COLUMNS = ["id", "rrf", "words_rank", "vector_score", "served_by"];

const python = (canonical: string) => `sha256:${createHash("sha256").update(canonical).digest("hex")}`;

async function run(rows = ROWS) {
  const wire = `{"columns":${JSON.stringify(COLUMNS)},"rows":${rows}}`;
  return { columns: COLUMNS, rows: JSON.parse(rows) as Row[], digest: await rowsDigest(wire) };
}

describe("a recorded search's digest, made again from a run on the copy", () => {
  it("reads which columns are floats from the run's own digest, whole values included", async () => {
    expect(await floatColumns(await run())).toEqual(new Set(["rrf", "vector_score"]));
  });

  it("equals the digest of the tool's payload as Python writes it: the typed text and the rows as hits", async () => {
    const expected = python(canonicalJson(`{"text":"pool unit","hits":${ROWS}}`));
    expect(await searchDigest(await run(), "pool unit")).toBe(expected);
    // Another text, or another row, is another digest.
    expect(await searchDigest(await run(), "pool")).not.toBe(expected);
  });

  it("says nothing when no choice of float columns reproduces the run's digest", async () => {
    const tampered = { ...(await run()), digest: "sha256:0" };
    expect(await searchDigest(tampered, "pool unit")).toBeNull();
  });
});
