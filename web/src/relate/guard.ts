/**
 * A conservative read-only check for Cypher, used only when the browser cannot give Relate
 * a read-only store (no OPFS, for example in a private window).
 *
 * Normally the worker reopens the loaded store with `readOnly`, and the engine itself
 * refuses every write. Without OPFS the store is an ordinary in-memory database, and the
 * WASM build offers no statement classification: its EXPLAIN plan hides writes inside
 * `CALL {}` and `FOREACH`, and reports `Catalog` for both `SHOW` and `CREATE CONSTRAINT`.
 * So this falls back to the words of the statement. It strips strings, comments and quoted
 * names, then refuses any write clause and any procedure outside a read-only allowlist. It
 * may refuse an unusual read; it does not let a write through. The engine also checks the
 * write counters after every statement as a second line of defence.
 */

const WRITE_CLAUSES = new Set(["CREATE", "MERGE", "SET", "DELETE", "DETACH", "REMOVE", "DROP", "ALTER", "FOREACH", "LOAD", "GRANT", "DENY", "REVOKE", "START", "STOP", "TERMINATE"]);

/** Procedures that only read. Anything else after CALL is refused. */
const READ_PROCEDURES = new Set([
  "db.labels",
  "db.relationshiptypes",
  "db.propertykeys",
  "db.schema.visualization",
  "db.schema.nodetypeproperties",
  "db.schema.reltypeproperties",
  "db.index.vector.querynodes",
  "db.index.fulltext.querynodes",
  "dbms.components",
  "dbms.procedures",
  "dbms.functions",
]);

/** Replace string literals, comments and backtick-quoted names with spaces. */
export function stripLiterals(statement: string): string {
  let out = "";
  let i = 0;
  while (i < statement.length) {
    const ch = statement.charAt(i);
    const next = statement.charAt(i + 1);
    if (ch === "/" && next === "/") {
      const end = statement.indexOf("\n", i);
      i = end === -1 ? statement.length : end;
      out += " ";
    } else if (ch === "/" && next === "*") {
      const end = statement.indexOf("*/", i + 2);
      i = end === -1 ? statement.length : end + 2;
      out += " ";
    } else if (ch === "'" || ch === '"' || ch === "`") {
      let j = i + 1;
      while (j < statement.length && statement.charAt(j) !== ch) j += statement.charAt(j) === "\\" ? 2 : 1;
      i = j + 1;
      out += " ";
    } else {
      out += ch;
      i += 1;
    }
  }
  return out;
}

export interface GuardVerdict {
  ok: boolean;
  reason?: string;
}

/** Decide whether `statement` is safe to run on a writable in-memory store. */
export function checkReadOnly(statement: string): GuardVerdict {
  const text = stripLiterals(statement);
  for (const call of text.matchAll(/\bCALL\s+([A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)+)/gi)) {
    const procedure = (call[1] ?? "").replace(/\s+/g, "");
    if (!READ_PROCEDURES.has(procedure.toLowerCase())) {
      return { ok: false, reason: `procedure ${procedure} is not on the read-only list` };
    }
  }
  // Words that are property keys (n.set), labels (:Set), parameters ($set), map keys ({set: 1})
  // or variables before a label ((start:Model)) are not clauses; drop them before looking for
  // clause keywords. Names after `.`, `:` and `$` go first, keeping the punctuation, so the
  // variable in front of a label is still followed by its colon.
  const words =
    text
      .replace(/([.:$])\s*[A-Za-z_]\w*/g, "$1")
      .replace(/[A-Za-z_]\w*\s*:/g, " ")
      .match(/[A-Za-z_]\w*/g) ?? [];
  for (let i = 0; i < words.length; i += 1) {
    const word = (words[i] ?? "").toUpperCase();
    if (WRITE_CLAUSES.has(word)) return { ok: false, reason: `${word} would write to the graph` };
    if (word === "IN" && (words[i + 1] ?? "").toUpperCase() === "TRANSACTIONS") {
      return { ok: false, reason: "CALL … IN TRANSACTIONS is for batched writes" };
    }
  }
  return { ok: true };
}
