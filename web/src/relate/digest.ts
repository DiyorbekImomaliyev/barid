/**
 * The digest of a query result: `sha256:` and the hex SHA-256 of `{"columns": [...], "rows": [...]}` as canonical
 * JSON. It is the digest the Python side records for every query run (`barid.agent.digest.rows_digest`), so a result
 * from the browser, the CLI or the agent's ledger can be compared by digest alone.
 *
 * Canonical JSON must equal Python's `json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`
 * byte for byte. JavaScript and Python print strings, integers, booleans and null alike; they differ on floats.
 * Relate's wire JSON writes a FLOAT as `5200.0` and an INTEGER as `5200`, but `JSON.parse` turns both into the
 * number 5200, while Python prints the float back as `5200.0`. So the digest parses the wire text again, keeping
 * each number's source text, and prints floats the way Python's `repr` does.
 */

/** A number exactly as the wire text wrote it, and whether that text was a float. */
class Lexeme {
  readonly text: string;
  readonly value: number;

  constructor(text: string, value: number) {
    this.text = text;
    this.value = value;
  }

  get float(): boolean {
    return /[.eE]/.test(this.text);
  }
}

type Canonical = null | boolean | string | Lexeme | Canonical[] | { [key: string]: Canonical };

/** `JSON.parse` with the reviver's third argument: the source text of each primitive (ES2026). */
type ParseWithSource = (text: string, reviver: (key: string, value: unknown, context?: { source?: string }) => unknown) => unknown;

function parseKeepingNumbers(text: string): Canonical {
  return (JSON.parse as ParseWithSource)(text, (_key, value, context) =>
    typeof value === "number" ? new Lexeme(context?.source ?? JSON.stringify(value), value) : value,
  ) as Canonical;
}

/**
 * A float as Python's `repr` prints it: the shortest digits that round-trip (as in JavaScript), in fixed notation
 * with at least one decimal unless the decimal exponent is below -4 or above 15, then as `1.5e-07` or `1e+16`.
 */
export function pythonFloat(x: number): string {
  if (!Number.isFinite(x)) throw new RangeError(`JSON has no ${String(x)}.`);
  if (x === 0) return Object.is(x, -0) ? "-0.0" : "0.0";
  const sign = x < 0 ? "-" : "";
  const [mantissa = "", exponent = "0"] = Math.abs(x).toExponential().split("e");
  const digits = mantissa.replace(".", "");
  // The value is 0.<digits> times ten to the power `point`.
  const point = Number(exponent) + 1;
  if (point < -3 || point > 16) {
    const e = point - 1;
    const lead = digits.length > 1 ? `${digits.slice(0, 1)}.${digits.slice(1)}` : digits;
    return `${sign}${lead}e${e < 0 ? "-" : "+"}${String(Math.abs(e)).padStart(2, "0")}`;
  }
  if (point <= 0) return `${sign}0.${"0".repeat(-point)}${digits}`;
  if (point >= digits.length) return `${sign}${digits}${"0".repeat(point - digits.length)}.0`;
  return `${sign}${digits.slice(0, point)}.${digits.slice(point)}`;
}

/** Python's `sort_keys` orders by code point; JavaScript's default sort orders by UTF-16 unit. */
function byCodePoint(a: string, b: string): number {
  const x = Array.from(a, (c) => c.codePointAt(0) ?? 0);
  const y = Array.from(b, (c) => c.codePointAt(0) ?? 0);
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    const d = (x[i] ?? 0) - (y[i] ?? 0);
    if (d !== 0) return d;
  }
  return x.length - y.length;
}

function canonical(value: Canonical): string {
  if (value instanceof Lexeme) return value.float ? pythonFloat(value.value) : value.text;
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value).sort(byCodePoint);
    return `{${keys.map((k) => `${JSON.stringify(k)}:${canonical(value[k] ?? null)}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

/** Canonical JSON of a wire JSON text, float for float as Python prints it. */
export function canonicalJson(wire: string): string {
  return canonical(parseKeepingNumbers(wire));
}

/** The digest of the `columns` and `rows` of a Relate result envelope, given as its wire JSON text. */
export async function rowsDigest(envelope: string): Promise<string> {
  const { columns, rows } = parseKeepingNumbers(envelope) as { columns: Canonical; rows: Canonical };
  // Browsers give WebCrypto's digest only to secure pages (HTTPS or localhost), as they do OPFS.
  const subtle = globalThis.crypto.subtle as SubtleCrypto | undefined;
  if (!subtle) throw new Error("Query digests need WebCrypto, which this page does not have: open Barid over HTTPS.");
  const hash = await subtle.digest("SHA-256", new TextEncoder().encode(canonical({ columns, rows })));
  return `sha256:${Array.from(new Uint8Array(hash), (b) => b.toString(16).padStart(2, "0")).join("")}`;
}
