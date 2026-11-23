import { ArrowUpRight, Braces, Check, Copy } from "lucide-react";
import { Popover } from "radix-ui";
import { useState } from "react";
import { Link } from "react-router";

import type { AppQuery } from "@/data/queries";
import type { CypherState } from "@/data/hooks";
import { formatMs, pluralise } from "@/lib/format";
import { consoleHref } from "@/lib/links";
import type { Params } from "@/relate/types";

import { CypherCode } from "./cypher-code";
import { Button } from "./ui/button";

interface QueryInfoProps {
  query: AppQuery;
  params?: Params;
  state?: CypherState;
}

/** "Where does this number come from?": the exact statement, its parameters and timing. */
export function QueryInfo({ query, params = query.defaults, state }: QueryInfoProps) {
  const [copied, setCopied] = useState(false);
  const entries = Object.entries(params);
  const copy = () => {
    void navigator.clipboard.writeText(query.statement).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={`Show the Cypher behind “${query.title}”`} title="Show query">
          <Braces />
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="end"
          sideOffset={6}
          collisionPadding={12}
          className="z-50 w-[min(560px,calc(100vw-24px))] animate-rise-in rounded-lg border border-border bg-surface shadow-md outline-none"
        >
          <div className="flex items-start justify-between gap-3 px-4 pt-3.5 pb-2.5">
            <div className="min-w-0">
              <p className="text-sm font-medium text-fg">{query.title}</p>
              <p className="mt-0.5 text-xs text-fg-3">{query.description}</p>
            </div>
            <Button variant="ghost" size="icon-sm" onClick={copy} aria-label="Copy statement" title="Copy statement">
              {copied ? <Check className="text-good-text" /> : <Copy />}
            </Button>
          </div>
          <div className="px-4">
            <CypherCode statement={query.statement} className="max-h-72" />
          </div>
          {entries.length ? (
            <dl className="flex flex-wrap gap-1.5 px-4 pt-2.5">
              {entries.map(([key, value]) => (
                <div key={key} className="inline-flex items-center gap-1 rounded-sm bg-surface-2 px-1.5 py-0.5 font-mono text-xs">
                  <dt className="text-serious-text">${key}</dt>
                  <dd className="max-w-48 truncate text-fg-2">= {JSON.stringify(value)}</dd>
                </div>
              ))}
            </dl>
          ) : null}
          <div className="mt-3 flex items-center justify-between gap-3 border-t border-border px-4 py-2.5 text-xs text-fg-3">
            <span className="tabular">
              {state?.result
                ? `${pluralise(state.result.rows.length, "row")} · ${formatMs(state.result.elapsedMs)} in Relate`
                : state?.error
                  ? "Failed"
                  : "Read-only, parameterised"}
            </span>
            <Link
              to={consoleHref(query, params)}
              className="inline-flex items-center gap-1 font-medium text-accent-text hover:underline"
            >
              Open in console
              <ArrowUpRight className="size-3.5" />
            </Link>
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
