/**
 * A small Cypher scanner for highlighting and for the console's parameter form. It only
 * needs to be right about strings, comments and `$params`; everything else is colour.
 */

export type TokenKind = "keyword" | "function" | "string" | "number" | "comment" | "param" | "label" | "text";

export interface Token {
  kind: TokenKind;
  text: string;
}

const KEYWORDS = new Set(
  `MATCH OPTIONAL WHERE RETURN WITH ORDER BY LIMIT SKIP AS AND OR NOT XOR IN IS NULL TRUE FALSE DISTINCT
   CASE WHEN THEN ELSE END CALL UNWIND EXISTS COUNT COLLECT SEARCH VECTOR FULLTEXT INDEX FOR SCORE YIELD
   UNION ALL ASC DESC ASCENDING DESCENDING STARTS ENDS CONTAINS EXPLAIN PROFILE SHOW CREATE MERGE SET
   DELETE DETACH REMOVE DROP FOREACH LOAD ON`
    .split(/\s+/)
    .filter(Boolean),
);
/** Keywords that also open a subquery, so `COUNT {` and `count(` read differently. */
const CALLABLE_KEYWORDS = new Set(["EXISTS", "COUNT", "COLLECT"]);

const SCANNER =
  /(?<comment>\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|(?<string>'(?:[^'\\]|\\.)*(?:'|$)|"(?:[^"\\]|\\.)*(?:"|$))|(?<quoted>`[^`]*(?:`|$))|(?<param>\$[A-Za-z_][A-Za-z0-9_]*)|(?<number>\b\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\b)|(?<word>[A-Za-z_][A-Za-z0-9_]*)|(?<space>\s+)|(?<other>[\s\S])/gy;

const OPENERS: Record<string, string> = { ")": "(", "]": "[", "}": "{" };

/** Split a statement into coloured tokens; joining every `text` gives the input back. */
export function tokenize(statement: string): Token[] {
  const tokens: Token[] = [];
  const push = (kind: TokenKind, text: string) => {
    const last = tokens.at(-1);
    if (last?.kind === kind && (kind === "text" || kind === "label")) last.text += text;
    else tokens.push({ kind, text });
  };
  const stack: string[] = [];
  let labelNext = false;
  let afterLabel = false;
  const re = new RegExp(SCANNER.source, SCANNER.flags);
  for (let match = re.exec(statement); match; match = re.exec(statement)) {
    const g = match.groups ?? {};
    const text = match[0];
    const inPattern = stack.at(-1) === "(" || stack.at(-1) === "[";
    if (g.space !== undefined) {
      push("text", text);
      continue;
    }
    if (g.word !== undefined && labelNext) {
      push("label", text);
      labelNext = false;
      afterLabel = true;
      continue;
    }
    labelNext = false;
    if (g.other !== undefined) {
      if (text === ":" && inPattern) {
        push("label", text);
        labelNext = true;
      } else if ((text === "|" || text === "&") && inPattern && afterLabel) {
        push("label", text);
        labelNext = true;
      } else {
        if ("([{".includes(text)) stack.push(text);
        const opener = OPENERS[text];
        if (opener && stack.at(-1) === opener) stack.pop();
        push("text", text);
      }
      afterLabel = false;
      continue;
    }
    afterLabel = false;
    if (g.comment !== undefined) push("comment", text);
    else if (g.string !== undefined) push("string", text);
    else if (g.param !== undefined) push("param", text);
    else if (g.number !== undefined) push("number", text);
    else if (g.word !== undefined) {
      const upper = text.toUpperCase();
      const call = /^\s*\(/.test(statement.slice(re.lastIndex));
      if (KEYWORDS.has(upper) && !(call && CALLABLE_KEYWORDS.has(upper))) {
        push("keyword", text);
      } else push(call ? "function" : "text", text);
    } else push("text", text);
  }
  return tokens;
}

/** `$name` parameters in order of first use, ignoring strings and comments. */
export function findParams(statement: string): string[] {
  const seen = new Set<string>();
  for (const token of tokenize(statement)) {
    if (token.kind === "param") seen.add(token.text.slice(1));
  }
  return [...seen];
}

/** Console input to a parameter value: JSON when it parses (25, true, ["a"]), else text. */
export function parseParamValue(text: string): unknown {
  const trimmed = text.trim();
  if (trimmed === "") return "";
  try {
    return JSON.parse(trimmed) as unknown;
  } catch {
    return text;
  }
}

/** The inverse of `parseParamValue`, for prefilling the form. */
export function formatParamValue(value: unknown): string {
  if (typeof value === "string") return parseParamValue(value) === value ? value : JSON.stringify(value);
  return value === undefined ? "" : JSON.stringify(value);
}
