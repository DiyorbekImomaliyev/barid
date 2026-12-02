import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { DATASET_FIELDS, FIELDS, SCREEN_READS } from "@/data/fields/registry";

const SRC = fileURLToPath(new URL("../", import.meta.url));

/** Every source file under `web/src`, by its path from there. */
function sources(dir = ""): string[] {
  return readdirSync(`${SRC}${dir}`, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? sources(`${dir}${e.name}/`) : /\.tsx?$/.test(e.name) ? [`${dir}${e.name}`] : [],
  );
}

/** Words that name a sample-data path: a fixture source, the sample campus, the pill that labelled them. */
const SAMPLE_PATHS = /(source-fixture|data\/samples|data\/campus|sample-pill|review-sample|public\/fixtures|\.\/fixtures\/)/;

describe("no sample data", () => {
  it("has no module that imports or fetches a fixture source", () => {
    const offenders = sources()
      .filter((file) => file !== "data/no-sample-data.test.ts")
      .filter((file) => SAMPLE_PATHS.test(readFileSync(`${SRC}${file}`, "utf8")));
    expect(offenders).toEqual([]);
  });

  it("reads every field of the Dataset and of the screens from the store, its bundle or the visitor's copy", () => {
    const origins = [...DATASET_FIELDS.map((f) => FIELDS[f].origin), ...Object.values(SCREEN_READS).map((r) => r.origin)];
    expect(origins.filter((o) => !["relate", "bundle", "copy"].includes(o))).toEqual([]);
  });
});
