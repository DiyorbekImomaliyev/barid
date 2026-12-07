import { canonicalJson } from "@/relate/digest";
import type { RunResult } from "@/relate/types";

/**
 * The digest a recorded `search` call carries, made again from a run of `agent_search` on the visitor's copy.
 *
 * The agent's search tool returns `{"text": <what the model typed>, "hits": <the rows>}` and the session records the
 * digest of that payload (`barid.agent.session.result_facts`: `sha256:` over Python's canonical JSON). A run in the
 * browser has its rows parsed, which loses one thing Python's JSON keeps: whether a whole number was a float
 * (`1.0`) or an integer (`1`). Which columns are floats is read from the run itself: a column with a fractional
 * value is a float column, and the columns whose values are all whole are tried both ways until the run's own
 * digest (`{"columns", "rows"}`, made by the worker from Relate's wire text) comes out equal. That choice is then
 * exact, and the payload's digest is made with it. When no choice reproduces the run's digest there is nothing
 * exact to compare, and the answer is null.
 */

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };

/** A whole number written as a float, so `canonicalJson` prints it as Python does ("1.0"). */
const FLOAT = "\u0000float:";

function marked(value: unknown, float: boolean): Json {
  if (typeof value === "number") return float && Number.isInteger(value) ? `${FLOAT}${String(value)}.0` : value;
  if (Array.isArray(value)) return value.map((v) => marked(v, float));
  if (value !== null && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, marked(v, float)]));
  return value as Json;
}

/** Canonical JSON of `value`, the numbers of the `floats` columns of each row written as floats. */
function canonical(value: Record<string, Json>, rowsKey: string, floats: ReadonlySet<string>): string {
  const rows = value[rowsKey];
  const shaped = {
    ...value,
    [rowsKey]: Array.isArray(rows) ? rows.map((r) => (r !== null && typeof r === "object" && !Array.isArray(r) ? Object.fromEntries(Object.entries(r).map(([k, v]) => [k, marked(v, floats.has(k))])) : r)) : rows,
  };
  const wire = JSON.stringify(shaped).replace(/"\\u0000float:([^"]*)"/g, "$1");
  return canonicalJson(wire);
}

async function sha256(text: string): Promise<string> {
  const subtle = globalThis.crypto.subtle as SubtleCrypto | undefined;
  if (!subtle) throw new Error("Query digests need WebCrypto, which this page does not have: open Barid over HTTPS.");
  const hash = await subtle.digest("SHA-256", new TextEncoder().encode(text));
  return `sha256:${Array.from(new Uint8Array(hash), (b) => b.toString(16).padStart(2, "0")).join("")}`;
}

function numbersIn(value: unknown, out: number[] = []): number[] {
  if (typeof value === "number") out.push(value);
  else if (Array.isArray(value)) for (const v of value) numbersIn(v, out);
  else if (value !== null && typeof value === "object") for (const v of Object.values(value)) numbersIn(v, out);
  return out;
}

/** At most this many all-whole columns are tried both ways (2^n digests). */
const MAX_UNSURE = 8;

/** The float columns of a run, checked against its own digest; null when no choice reproduces it. */
export async function floatColumns(run: Pick<RunResult, "columns" | "rows" | "digest">): Promise<Set<string> | null> {
  const numeric = run.columns.map((c) => ({ c, values: run.rows.flatMap((r) => numbersIn(r[c])) })).filter((x) => x.values.length > 0);
  const sure = numeric.filter((x) => x.values.some((v) => !Number.isInteger(v))).map((x) => x.c);
  const unsure = numeric.filter((x) => x.values.every((v) => Number.isInteger(v))).map((x) => x.c);
  if (unsure.length > MAX_UNSURE) return null;
  const envelope = { columns: run.columns, rows: run.rows as Json[] };
  for (let mask = 0; mask < 1 << unsure.length; mask++) {
    const floats = new Set([...sure, ...unsure.filter((_, i) => mask & (1 << i))]);
    if ((await sha256(canonical(envelope, "rows", floats))) === run.digest) return floats;
  }
  return null;
}

/** The digest of the search tool's payload for `text` over this run's rows, as the session records it. */
export async function searchDigest(run: Pick<RunResult, "columns" | "rows" | "digest">, text: string): Promise<string | null> {
  const floats = await floatColumns(run);
  if (!floats) return null;
  return sha256(canonical({ hits: run.rows as Json[], text }, "hits", floats));
}
