import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { runInNewContext } from "node:vm";

import { describe, expect, it } from "vitest";

import { LOOPBACK_HOSTS } from "@/views/live/connect";

import { buildId, POLICY_TAG } from "./build";

const html = readFileSync(fileURLToPath(new URL("../../index.html", import.meta.url)), "utf8");
/** The page a static host serves for a path it does not have (GitHub Pages' `404.html`). */
const missing = readFileSync(fileURLToPath(new URL("../../public/404.html", import.meta.url)), "utf8");

function policy(page = html): Map<string, string[]> {
  const content = /http-equiv="Content-Security-Policy"\s+content="([^"]+)"/.exec(page)?.[1] ?? "";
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

const inline = (page: string) => [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1] ?? "");
const hashOf = (script: string) => `'sha256-${createHash("sha256").update(script).digest("base64")}'`;

describe("the page for a path the site does not have", () => {
  /** Where the page sends a visitor who asked for this address. */
  function sent(address: string): string {
    const url = new URL(address);
    let to = "";
    const location = { hostname: url.hostname, pathname: url.pathname, search: url.search, hash: url.hash, replace: (v: string) => (to = v) };
    for (const script of inline(missing)) runInNewContext(script, { location });
    return to;
  }

  it("keeps the app's policy: this origin only, and its one inline script by its hash", () => {
    const directives = policy(missing);
    expect(directives.get("default-src")).toEqual(["'self'"]);
    expect(directives.get("object-src")).toEqual(["'none'"]);
    const scripts = inline(missing);
    expect(scripts).toHaveLength(1);
    expect(directives.get("script-src")).toEqual(scripts.map(hashOf));
    expect(missing).not.toMatch(/<script[^>]+src=/);
  });

  it("sends a GitHub Pages visitor to the app under the project's path, the rest of the path as its route", () => {
    expect(sent("https://owner.github.io/barid/today")).toBe("/barid/#/today");
    expect(sent("https://owner.github.io/barid/findings/C-x/review?site=hotel")).toBe("/barid/#/findings/C-x/review?site=hotel");
    expect(sent("https://owner.github.io/barid/404.html")).toBe("/barid/");
    expect(sent("https://owner.github.io/barid/old#/tonight")).toBe("/barid/#/tonight");
  });

  it("sends a visitor anywhere else to the root", () => {
    expect(sent("http://127.0.0.1:4173/404.html")).toBe("/");
    expect(sent("http://localhost/today")).toBe("/#/today");
  });
});

describe("the offline shell's build id", () => {
  it("is the same for the same files in any order, and changes with any file", () => {
    expect(buildId(["a.js", "b.css"])).toBe(buildId(["b.css", "a.js"]));
    expect(buildId(["a.js", "b.css"])).not.toBe(buildId(["a.js", "c.css"]));
    expect(buildId([])).toMatch(/^[0-9a-f]{8}$/);
  });
});
