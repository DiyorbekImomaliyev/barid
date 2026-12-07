import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { LOOPBACK_HOSTS } from "@/views/live/connect";

import { buildId, POLICY_TAG } from "./build";

const html = readFileSync(fileURLToPath(new URL("../../index.html", import.meta.url)), "utf8");

function policy(): Map<string, string[]> {
  const content = /http-equiv="Content-Security-Policy"\s+content="([^"]+)"/.exec(html)?.[1] ?? "";
  return new Map(
    content
      .split(";")
      .map((d) => d.trim().split(/\s+/))
      .filter((parts) => parts[0])
      .map(([name = "", ...values]) => [name, values]),
  );
}

describe("the page's content security policy", () => {
  const directives = policy();

  it("allows this origin only, for every kind of resource", () => {
    expect(directives.get("default-src")).toEqual(["'self'"]);
    for (const [name, values] of directives) {
      for (const value of values) {
        const allowed = value.startsWith("'") || (name === "connect-src" && LOOPBACK_HOSTS.some((host) => value === `http://${host}:*`));
        expect(allowed, `${name} ${value}`).toBe(true);
      }
    }
    expect(directives.get("object-src")).toEqual(["'none'"]);
  });

  it("lets the Live screen reach exactly the loopback hosts it accepts", () => {
    expect(directives.get("connect-src")).toEqual(["'self'", ...LOOPBACK_HOSTS.map((host) => `http://${host}:*`)]);
  });

  it("runs no inline script but by its hash, and evaluates no string as code", () => {
    const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => `'sha256-${createHash("sha256").update(m[1] ?? "").digest("base64")}'`);
    expect(scripts.length).toBeGreaterThan(0);
    expect(directives.get("script-src")).toEqual(["'self'", ...scripts]);
    expect([...directives.values()].flat()).not.toContain("'unsafe-eval'");
  });

  it("uses no directive a meta tag cannot carry (the browser would warn)", () => {
    for (const name of ["frame-ancestors", "report-uri", "report-to", "sandbox"]) expect(directives.has(name), name).toBe(false);
  });

  it("is left out by the dev server only", () => {
    expect(POLICY_TAG.test(html)).toBe(true);
    expect(html.replace(POLICY_TAG, "")).not.toContain("Content-Security-Policy");
  });
});

describe("the offline shell's build id", () => {
  it("is the same for the same files in any order, and changes with any file", () => {
    expect(buildId(["a.js", "b.css"])).toBe(buildId(["b.css", "a.js"]));
    expect(buildId(["a.js", "b.css"])).not.toBe(buildId(["a.js", "c.css"]));
    expect(buildId([])).toMatch(/^[0-9a-f]{8}$/);
  });
});
