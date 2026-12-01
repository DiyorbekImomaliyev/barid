import { describe, expect, it } from "vitest";

import { canonicalJson, pythonFloat, rowsDigest } from "./digest";

/**
 * A Relate envelope with every case where JavaScript and Python print JSON differently: integral and exponent
 * floats, an integer past 2^53, keys that sort differently by UTF-16 unit and by code point, escapes.
 */
const ENVELOPE = String.raw`{"columns":["z","a","é","ﬀ","𝒳"],"columnTypes":["FLOAT","LIST","MAP","INTEGER","STRING"],"rows":[{"z":5200.0,"a":[1.0,2,0.00001,1e+16,1e15,-0.0,0.30000000000000004,123.456,1.5e-7,-2.5e+20],"é":{"q":"tab\tquote\"nul\u0001","b":null,"a":true},"ﬀ":12345678901234567890,"𝒳":"2024-01-01T07:00:00+03:00[Asia/Qatar]"}],"stats":{"nodes_created":0},"elapsed_ms":1.25,"error":null}`;

/** `barid.agent.digest.rows_digest(columns, rows)` in Python, over `json.loads(ENVELOPE)`. */
const PYTHON_DIGEST = "sha256:0af6101cfe7961f1c32ca1bfd1f2feb5dd575f361999995fa3628ad28ebee4d4";

describe("rows digest", () => {
  it("equals the digest the Python side records for the same result", async () => {
    expect(await rowsDigest(ENVELOPE)).toBe(PYTHON_DIGEST);
  });

  it("covers only the columns and rows, not timings or counters", async () => {
    const timed = ENVELOPE.replace('"elapsed_ms":1.25', '"elapsed_ms":99.5').replace('"nodes_created":0', '"nodes_created":7');
    expect(await rowsDigest(timed)).toBe(PYTHON_DIGEST);
  });

  it("tells a float from an integer of the same value, as the wire text does", async () => {
    const float = await rowsDigest('{"columns":["n"],"rows":[{"n":5200.0}]}');
    const integer = await rowsDigest('{"columns":["n"],"rows":[{"n":5200}]}');
    expect(float).not.toBe(integer);
  });
});

describe("canonical JSON", () => {
  it("sorts keys by code point and prints floats as Python does", () => {
    expect(canonicalJson('{"b":[1.0,2],"a":{"y":1e-7,"x":"é"}}')).toBe('{"a":{"x":"é","y":1e-07},"b":[1.0,2]}');
  });

  it.each([
    [0, "0.0"],
    [-0, "-0.0"],
    [1, "1.0"],
    [0.1, "0.1"],
    [0.0001, "0.0001"],
    [0.00001, "1e-05"],
    [123456789012345.6, "123456789012345.6"],
    [1e15, "1000000000000000.0"],
    [1e16, "1e+16"],
    [1.5e300, "1.5e+300"],
    [-2.5e-10, "-2.5e-10"],
    [5e-324, "5e-324"],
  ])("prints %s as Python's repr: %s", (value, text) => {
    expect(pythonFloat(value)).toBe(text);
  });
});
