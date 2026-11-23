import { useMemo } from "react";

import { cn } from "@/lib/cn";
import { tokenize, type TokenKind } from "@/lib/cypher";

const COLOURS: Record<TokenKind, string | undefined> = {
  keyword: "text-accent-text font-medium",
  function: "text-info-text",
  string: "text-good-text",
  number: "text-serious-text",
  comment: "text-fg-3 italic",
  param: "text-serious-text font-medium",
  label: "text-warning-text",
  text: undefined,
};

/** Highlighted Cypher. The spans only colour text, so copying gives the exact statement. */
export function CypherTokens({ statement }: { statement: string }) {
  const tokens = useMemo(() => tokenize(statement), [statement]);
  return (
    <>
      {tokens.map((token, i) => (
        <span key={i} className={COLOURS[token.kind]}>
          {token.text}
        </span>
      ))}
    </>
  );
}

export function CypherCode({ statement, className }: { statement: string; className?: string }) {
  return (
    <pre
      className={cn(
        "scrollbar-thin overflow-auto rounded-md border border-border bg-surface-2 p-3 font-mono text-xs leading-5 text-fg",
        className,
      )}
    >
      <code>
        <CypherTokens statement={statement} />
      </code>
    </pre>
  );
}
