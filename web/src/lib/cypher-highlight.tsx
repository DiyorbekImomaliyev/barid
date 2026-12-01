import type { ReactNode } from "react";

const KEYWORDS =
  /\b(MATCH|OPTIONAL|WHERE|RETURN|WITH|ORDER|BY|LIMIT|AS|AND|OR|NOT|IS|NULL|IN|COLLECT|EXISTS|UNWIND|DISTINCT|CASE|WHEN|THEN|ELSE|END|COUNT|CALL|DESC|ASC|SKIP|true|false)\b/;

/** Minimal Cypher colouring: keywords strong, labels and types accent, strings muted, comments faint. */
export function highlightCypher(src: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\/\/[^\n]*)|('(?:[^'\\]|\\.)*')|(\$[A-Za-z_]\w*)|(:[A-Z][A-Za-z_]*)|\b([A-Za-z_]+)\b|(\s+|.)/g;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(src))) {
    const [all, comment, str, param, label, word] = m;
    const k = i++;
    if (comment)
      out.push(
        <span key={k} className="text-text-3">
          {comment}
        </span>,
      );
    else if (str)
      out.push(
        <span key={k} className="text-text-2">
          {str}
        </span>,
      );
    else if (param)
      out.push(
        <span key={k} className="text-accent">
          {param}
        </span>,
      );
    else if (label)
      out.push(
        <span key={k} className="text-accent">
          {label}
        </span>,
      );
    else if (word && KEYWORDS.test(word) && word.toUpperCase() === word)
      out.push(
        <span key={k} className="font-semibold text-text">
          {word}
        </span>,
      );
    else out.push(all);
  }
  return out;
}
