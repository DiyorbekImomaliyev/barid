// Size budget: the JavaScript the first screen loads (the entry script and its modulepreload
// chunks, read from the build's index.html) must stay under the budget, gzipped.
// Usage: node scripts/size-budget.mjs [distDir] [budgetKb]
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { gzipSync } from "node:zlib";

const dist = resolve(process.argv[2] ?? "web/dist");
const budgetKb = Number(process.argv[3] ?? 350);

const html = readFileSync(resolve(dist, "index.html"), "utf8");
const refs = [
  ...html.matchAll(/<script[^>]*\ssrc="([^"]+\.js)"/g),
  ...html.matchAll(/<link[^>]*rel="modulepreload"[^>]*\shref="([^"]+\.js)"/g),
].map((m) => m[1]);
const files = [...new Set(refs)];
if (files.length === 0) {
  console.error("size-budget: no script found in index.html; is this a production build?");
  process.exit(2);
}

const rows = files
  .map((f) => ({ file: f, gzip: gzipSync(readFileSync(resolve(dirname(resolve(dist, "index.html")), f))).length }))
  .sort((a, b) => b.gzip - a.gzip);
const total = rows.reduce((n, r) => n + r.gzip, 0);
const kb = (n) => (n / 1000).toFixed(1);

for (const r of rows) console.log(`${kb(r.gzip).padStart(7)} kB  ${r.file.replace(/^\.\//, "")}`);
console.log(`${kb(total).padStart(7)} kB  initial JS, gzip (budget ${String(budgetKb)} kB)`);

if (total > budgetKb * 1000) {
  console.error(`size-budget: over by ${kb(total - budgetKb * 1000)} kB; largest chunk: ${rows[0].file.replace(/^\.\//, "")} (${kb(rows[0].gzip)} kB)`);
  process.exit(1);
}
