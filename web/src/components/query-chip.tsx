import { Braces, Copy, Table2 } from "lucide-react";
import { Popover, Tabs } from "radix-ui";
import { useState } from "react";

import type { QueryDef, QueryRun } from "@/data/types";
import { cn } from "@/lib/cn";
import { tokenNumber } from "@/lib/tokens";
import { highlightCypher } from "@/lib/cypher-highlight";
import { dayYear, int, queryLabel } from "@/lib/format";

function cell(v: unknown): string {
  if (v === null || v === undefined) return "–";
  if (Array.isArray(v)) return v.length > 3 ? `${v.slice(0, 3).map(cell).join(", ")} +${String(v.length - 3)}` : v.map(cell).join(", ");
  // No raw JSON in the table; an object reads as "name value · name value".
  if (typeof v === "object")
    return Object.entries(v as Record<string, unknown>)
      .slice(0, 3)
      .map(([k, x]) => `${words(k)} ${cell(x)}`)
      .join(" · ");
  if (typeof v === "number") return Number.isInteger(v) ? int(v) : v.toLocaleString("en-GB", { maximumFractionDigits: 2 });
  if (typeof v === "string" || typeof v === "boolean") return String(v);
  return "";
}

/** "zone_id" → "Zone id": column names in words. */
function words(k: string): string {
  const w = k.replace(/_/g, " ").trim();
  return w.charAt(0).toUpperCase() + w.slice(1);
}

function plural(n: number, word: string) {
  return `${n.toLocaleString("en-GB")} ${word}${n === 1 ? "" : "s"}`;
}

/** Every number and every agent sentence carries its query. The popover mirrors Neo4j Query. */
export function QueryChip({
  run,
  def,
  defaultOpen = false,
  className,
}: {
  run: QueryRun;
  def: QueryDef | undefined;
  defaultOpen?: boolean;
  className?: string;
}) {
  const [copied, setCopied] = useState(false);
  const rows = run.recorded_rows;
  return (
    <Popover.Root defaultOpen={defaultOpen}>
      <Popover.Trigger
        className={cn(
          "group inline-flex h-6 shrink-0 items-center gap-1.5 rounded-(--radius-sm) border border-border px-2 type-mono-12 text-text-2 transition-colors duration-(--dur-1)",
          "hover:border-border-strong hover:bg-hover hover:text-text data-[state=open]:border-accent data-[state=open]:bg-accent-subtle data-[state=open]:text-text",
          className,
        )}
        aria-label={`Checked query, ${queryLabel(run.query)}: ${plural(rows, "row")}. Show the query and rows`}
      >
        <Braces aria-hidden className="size-(--icon-sm)" />
        <span className="type-copy-12">{queryLabel(run.query)}</span>
        <span className="text-text-3">·</span>
        <span className="tabular">{plural(rows, "row")}</span>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          aria-label={`Checked query: ${queryLabel(run.query)}`}
          align="start"
          sideOffset={tokenNumber("space-unit") * 2}
          collisionPadding={16}
          className="z-(--z-popover) flex max-h-[min(var(--popover-max-h),var(--radix-popover-content-available-height))] w-(--popover-w) flex-col overflow-hidden rounded-(--radius-md) border border-border bg-raised shadow-e2"
        >
          <div className="flex items-start gap-3 border-b border-border-subtle p-4 pb-3">
            <div className="min-w-0 flex-1">
              <h3 className="type-heading-16 text-text">{def?.title ?? run.query}</h3>
              <p className="mt-0.5 type-copy-12 text-text-2">Checked Cypher query · building graph · data to 31 Dec 2025</p>
            </div>
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard.writeText(def?.cypher ?? "").then(() => {
                  setCopied(true);
                });
              }}
              className="inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) px-2 type-label-13 text-text-2 hover:bg-hover hover:text-text"
            >
              <Copy aria-hidden className="size-(--icon-sm)" />
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <Tabs.Root defaultValue="table" className="flex min-h-0 flex-1 flex-col">
            <Tabs.List aria-label="Query view" className="flex h-10 shrink-0 items-end gap-4 border-b border-border-subtle px-4">
              {[
                { v: "table", label: "Table", icon: Table2 },
                { v: "cypher", label: "Cypher", icon: Braces },
              ].map((t) => (
                <Tabs.Trigger
                  key={t.v}
                  value={t.v}
                  className="-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 border-transparent type-label-13 text-text-2 hover:text-text data-[state=active]:border-accent data-[state=active]:text-text"
                >
                  <t.icon aria-hidden className="size-(--icon-sm)" />
                  {t.label}
                </Tabs.Trigger>
              ))}
            </Tabs.List>
            <Tabs.Content value="table" className="min-h-0 flex-1 overflow-auto">
              {run.rows.length ? (
                <table className="w-full border-collapse type-copy-12">
                  <thead className="sticky top-0 bg-raised">
                    <tr>
                      {run.columns.map((c) => (
                        <th key={c} scope="col" className="h-8 border-b border-border-subtle px-3 text-left type-label-12 whitespace-nowrap text-text-2">
                          {words(c)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {run.rows.slice(0, 20).map((r, i) => (
                      <tr key={i} className="hover:bg-hover">
                        {run.columns.map((c) => {
                          const v = r[c];
                          return (
                            <td
                              key={c}
                              className={cn(
                                "h-8 border-b border-border-subtle px-3 whitespace-nowrap",
                                typeof v === "number" ? "text-right type-mono-12 tabular text-text" : "max-w-56 truncate text-text-2",
                              )}
                            >
                              {cell(v)}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="p-4 type-copy-13 text-text-2">This query returned no rows.</p>
              )}
            </Tabs.Content>
            <Tabs.Content value="cypher" className="min-h-0 flex-1 overflow-auto p-4">
              <p className="mb-2 type-copy-12 text-text-2">
                For auditors · query <span className="type-mono-12">{run.query}</span>
              </p>
              <pre className="rounded-(--radius-sm) bg-bg p-3 type-mono-12 whitespace-pre-wrap text-text-2">{highlightCypher(def?.cypher ?? "")}</pre>
              {Object.keys(run.params).length ? (
                <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 type-mono-12">
                  {Object.entries(run.params).map(([k, v]) => (
                    <div key={k} className="contents">
                      <dt className="text-accent">${k}</dt>
                      <dd className="text-text-2">{cell(v)}</dd>
                    </div>
                  ))}
                </dl>
              ) : null}
            </Tabs.Content>
          </Tabs.Root>
          <div className="flex items-center gap-2 border-t border-border-subtle px-4 py-2.5 type-copy-12 text-text-2">
            <span className="tabular">
              {plural(rows, "row")} · recorded {dayYear(new Date(run.at.replace(" ", "T")))}
            </span>
            <span>·</span>
            <span className="tabular">
              re-run today: {plural(run.rerun_rows, "row")} in {run.rerun_ms < 1 ? "<1" : String(Math.round(run.rerun_ms))} ms
            </span>
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
