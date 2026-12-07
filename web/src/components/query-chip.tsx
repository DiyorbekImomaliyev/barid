import { Braces, Copy, FileJson, Table2 } from "lucide-react";
import { Popover, Tabs } from "radix-ui";
import { useState, type ReactNode } from "react";

import { readCopy, useYourCopy } from "@/data/commands";
import { SITE } from "@/data/fields/bundle";
import { useStatements, type Read } from "@/data/fields/today";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";
import { cn } from "@/lib/cn";
import { highlightCypher } from "@/lib/cypher-highlight";
import { formatMs, int } from "@/lib/format";
import { tokenNumber } from "@/lib/tokens";
import { isQueryId, type QueryId } from "@/relate/catalogue";
import type { RunResult } from "@/relate/types";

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

/** The rows of a query as a table: column names in words, the first 20 rows. */
export function RowsTable({ columns, rows }: { columns: readonly string[]; rows: readonly Record<string, unknown>[] }) {
  if (!rows.length) return <p className="p-4 type-copy-13 text-text-2">This query returned no rows.</p>;
  return (
    <table className="w-full border-collapse type-copy-12">
      <thead className="sticky top-0 bg-raised">
        <tr>
          {columns.map((c) => (
            <th key={c} scope="col" className="h-8 border-b border-border-subtle px-3 text-left type-label-12 whitespace-nowrap text-text-2">
              {words(c)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.slice(0, 20).map((r, i) => (
          <tr key={i} className="hover:bg-hover">
            {columns.map((c) => {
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
  );
}

/** A statement with its parameters, as an auditor reads it. */
export function CypherBlock({ id, cypher, params }: { id: string; cypher: string; params: Record<string, unknown> }) {
  return (
    <>
      <p className="mb-2 type-copy-12 text-text-2">
        For auditors · query <span className="type-mono-12">{id}</span>
      </p>
      <pre className="rounded-(--radius-sm) bg-bg p-3 type-mono-12 whitespace-pre-wrap text-text-2">{highlightCypher(cypher)}</pre>
      {Object.keys(params).length ? (
        <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 type-mono-12">
          {Object.entries(params).map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-accent">${k}</dt>
              <dd className="text-text-2">{cell(v)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </>
  );
}

const TRIGGER = cn(
  "group inline-flex h-6 shrink-0 items-center gap-1.5 rounded-(--radius-sm) border border-border px-2 type-mono-12 text-text-2 transition-colors duration-(--dur-1)",
  "hover:border-border-strong hover:bg-hover hover:text-text data-[state=open]:border-accent data-[state=open]:bg-accent-subtle data-[state=open]:text-text",
);

const CONTENT =
  "z-(--z-popover) flex max-h-[min(var(--popover-max-h),var(--radix-popover-content-available-height))] w-(--popover-w) flex-col overflow-hidden rounded-(--radius-md) border border-border bg-raised shadow-e2";

/** The chip's popover: a title, Copy, the rows and the Cypher in two tabs, and a footer line. Mirrors Neo4j Query. */
function ChipBody({
  title,
  subtitle,
  cypher,
  table,
  code,
  footer,
}: {
  title: string;
  subtitle: string;
  cypher: string;
  table: ReactNode;
  code: ReactNode;
  footer: ReactNode;
}) {
  const [copied, setCopied] = useState(false);
  return (
    <>
      <div className="flex items-start gap-3 border-b border-border-subtle p-4 pb-3">
        <div className="min-w-0 flex-1">
          <h3 className="type-heading-16 text-text">{title}</h3>
          <p className="mt-0.5 type-copy-12 text-text-2">{subtitle}</p>
        </div>
        <button
          type="button"
          onClick={() => {
            void navigator.clipboard.writeText(cypher).then(() => {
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
          {table}
        </Tabs.Content>
        <Tabs.Content value="cypher" className="min-h-0 flex-1 overflow-auto p-4">
          {code}
        </Tabs.Content>
      </Tabs.Root>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-border-subtle px-4 py-2.5 type-copy-12 text-text-2">{footer}</div>
    </>
  );
}

/** The digest, short enough to read and compare: "sha256:3f2a…c41d". */
const shortDigest = (digest: string) => (digest.length > 24 ? `${digest.slice(0, 13)}…${digest.slice(-4)}` : digest);

/** The footer every live run shows: rows, the engine's time and the digest of the rows. */
export function RunFacts({ run }: { run: RunResult }) {
  return (
    <>
      <span className="tabular">{plural(run.rows.length, "row")}</span>
      <span>·</span>
      {run.origin === "export" ? (
        <span data-origin="export">from the export</span>
      ) : (
        <span className="tabular" data-ms>
          {formatMs(run.ms)}
        </span>
      )}
      {run.profile ? (
        <>
          <span>·</span>
          <span className="tabular" data-db-hits={run.profile.dbHits}>
            {plural(run.profile.dbHits, "db hit")}
          </span>
        </>
      ) : null}
      <span>·</span>
      <span className="type-mono-12" title={run.digest}>
        {shortDigest(run.digest)}
      </span>
    </>
  );
}

/**
 * Where a run's rows come from, in the chip's words: the visitor's copy, or the bundle's export of the same query shown
 * while the copy opened, and then whether the copy has run it again and found the same rows (`data/first-view.ts`).
 */
function useWhere(run: RunResult | undefined, now: boolean): string {
  const site = useSite() === "hotel" ? HOTEL_SITE : SITE;
  const { confirmed } = useYourCopy(site);
  if (run?.origin !== "export") return now ? "run now on your copy of the building graph" : "run on your copy of the building graph";
  return confirmed
    ? "the bundle's export of this query, confirmed on your copy of the building graph"
    : "the bundle's export of this query, with its digest; your copy is checking it";
}

/** A catalogue query run on the visitor's copy of the site on screen when the chip opens, unless its run is given. */
export function StoreQueryChip({
  query,
  params,
  label,
  run: given,
  className,
}: {
  query: string;
  params: Record<string, unknown>;
  /** What the number is, in two words; the catalogue id stays in the popover. */
  label: string;
  run?: RunResult | undefined;
  className?: string;
}) {
  const [read, setRead] = useState<Read<RunResult>>(given ? { phase: "ready", value: given } : { phase: "loading" });
  const site = useSite() === "hotel" ? HOTEL_SITE : SITE;
  const statements = useStatements();
  const statement = statements.phase === "ready" ? statements.value.get(query) : undefined;
  const shown: Read<RunResult> = given ? { phase: "ready", value: given } : read;
  const load = () => {
    if (given || read.phase === "ready") return;
    if (!isQueryId(query)) {
      setRead({ phase: "error", error: new Error(`"${query}" is not a catalogue query.`) });
      return;
    }
    const id: QueryId = query;
    readCopy(site)
      // The worker checks the parameters against the query's declared kinds before it runs.
      .then((copy) => copy.run(id, params as never))
      .then(
        (value) => {
          setRead({ phase: "ready", value });
        },
        (error: unknown) => {
          setRead({ phase: "error", error: error instanceof Error ? error : new Error(String(error)) });
        },
      );
  };
  const rows = shown.phase === "ready" ? plural(shown.value.rows.length, "row") : null;
  const where = useWhere(shown.phase === "ready" ? shown.value : undefined, true);
  return (
    <Popover.Root
      onOpenChange={(open) => {
        if (open) load();
      }}
    >
      <Popover.Trigger className={cn(TRIGGER, className)} aria-label={`Query behind ${label.toLowerCase()}${rows ? `: ${rows}` : ""}. Show the query, its rows and digest`}>
        <Braces aria-hidden className="size-(--icon-sm)" />
        <span className="type-copy-12">{label}</span>
        {rows ? (
          <>
            <span className="text-text-3">·</span>
            <span className="tabular">{rows}</span>
          </>
        ) : null}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content aria-label={`Query: ${label}`} align="start" sideOffset={tokenNumber("space-unit") * 2} collisionPadding={16} className={CONTENT}>
          <ChipBody
            title={statement?.title ?? query}
            subtitle={`Catalogue query · ${where}`}
            cypher={statement?.statement ?? ""}
            table={
              shown.phase === "ready" ? (
                <RowsTable columns={shown.value.columns} rows={shown.value.rows} />
              ) : (
                <p role="status" className="p-4 type-copy-13 text-text-2">
                  {shown.phase === "error" ? shown.error.message : "Running the query on your copy…"}
                </p>
              )
            }
            code={<CypherBlock id={query} cypher={statement?.statement ?? ""} params={params} />}
            footer={shown.phase === "ready" ? <RunFacts run={shown.value} /> : <span>Not run yet</span>}
          />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** A run already made, behind a trigger of the caller's own: its title, rows, Cypher and facts, as the chip shows them. */
export function RunPopover({ run, params, label, trigger }: { run: RunResult; params: Record<string, unknown>; label: string; trigger: ReactNode }) {
  const statements = useStatements();
  const statement = statements.phase === "ready" ? statements.value.get(run.id) : undefined;
  const where = useWhere(run, false);
  return (
    <Popover.Root>
      <Popover.Trigger asChild>{trigger}</Popover.Trigger>
      <Popover.Portal>
        <Popover.Content aria-label={`Query: ${label}`} align="start" sideOffset={tokenNumber("space-unit") * 2} collisionPadding={16} className={CONTENT}>
          <ChipBody
            title={statement?.title ?? run.id}
            subtitle={`Catalogue query · ${where}`}
            cypher={statement?.statement ?? ""}
            table={<RowsTable columns={run.columns} rows={run.rows} />}
            code={<CypherBlock id={run.id} cypher={statement?.statement ?? ""} params={params} />}
            footer={<RunFacts run={run} />}
          />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** A figure copied from a committed report into the bundle: the file, where it comes from and how to write it again. */
export function FileChip({ file, source, reproduce, licence, label }: { file: string; source: string; reproduce: string; licence: string; label: string }) {
  return (
    <Popover.Root>
      <Popover.Trigger className={TRIGGER} aria-label={`Source of ${label.toLowerCase()}: ${file}`}>
        <FileJson aria-hidden className="size-(--icon-sm)" />
        <span className="type-copy-12">{label}</span>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content aria-label={`Source: ${file}`} align="start" sideOffset={tokenNumber("space-unit") * 2} collisionPadding={16} className={cn(CONTENT, "gap-2 p-4")}>
          <h3 className="type-heading-16 text-text">{file}</h3>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 type-copy-12">
            <dt className="text-text-2">Copied from</dt>
            <dd className="type-mono-12 break-all text-text">{source}</dd>
            <dt className="text-text-2">Written by</dt>
            <dd className="type-mono-12 text-text">{reproduce}</dd>
            <dt className="text-text-2">Data licence</dt>
            <dd className="text-text">{licence}</dd>
          </dl>
          <p className="type-copy-12 text-text-2">The bundle carries the report&rsquo;s figures unchanged; the browser recomputes none of them.</p>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/**
 * A catalogue query that ran on another engine than the visitor's copy of the site (the portfolio's own copy, or a
 * live store served over HTTP): the same chip, with the run, the statement and where it ran given by the screen.
 */
export function RunChip({
  query,
  params,
  label,
  title,
  statement,
  where,
  run,
  failed,
  footer,
  className,
}: {
  query: string;
  params: Record<string, unknown>;
  label: string;
  title: string;
  statement: string;
  /** Where the query ran, after "Catalogue query · ". */
  where: string;
  run: RunResult | null;
  /** Why there is no run, when it failed. */
  failed?: string | undefined;
  /** Added to the footer after the run's facts. */
  footer?: ReactNode;
  className?: string;
}) {
  const rows = run ? plural(run.rows.length, "row") : null;
  return (
    <Popover.Root>
      <Popover.Trigger className={cn(TRIGGER, className)} aria-label={`Query behind ${label.toLowerCase()}${rows ? `: ${rows}` : ""}. Show the query, its rows and digest`}>
        <Braces aria-hidden className="size-(--icon-sm)" />
        <span className="type-copy-12">{label}</span>
        {rows ? (
          <>
            <span className="text-text-3">·</span>
            <span className="tabular">{rows}</span>
          </>
        ) : null}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content aria-label={`Query: ${label}`} align="start" sideOffset={tokenNumber("space-unit") * 2} collisionPadding={16} className={CONTENT}>
          <ChipBody
            title={title}
            subtitle={`Catalogue query · ${where}`}
            cypher={statement}
            table={
              run ? (
                <RowsTable columns={run.columns} rows={run.rows} />
              ) : (
                <p role="status" className="p-4 type-copy-13 text-text-2">
                  {failed ?? "Not run yet."}
                </p>
              )
            }
            code={<CypherBlock id={query} cypher={statement} params={params} />}
            footer={
              <>
                {run ? <RunFacts run={run} /> : <span>Not run yet</span>}
                {footer}
              </>
            }
          />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
