import { BookOpen, Check, Clock, Copy, Highlighter, History, LoaderCircle, Lock, Play, Rows3, SquareTerminal, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { CypherTokens } from "@/components/cypher-code";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Kbd } from "@/components/ui/kbd";
import { Select } from "@/components/ui/select";
import { EmptyState } from "@/components/ui/states";
import { ViewHeader } from "@/components/view-header";
import { useCypher, useDataset, useQueryLog } from "@/data/hooks";
import { EXPLORER_QUERIES, Q, type AppQuery } from "@/data/queries";
import { cn } from "@/lib/cn";
import { findParams, formatParamValue, parseParamValue } from "@/lib/cypher";
import { formatMs, formatNumber, pluralise } from "@/lib/format";
import { topologyHref } from "@/lib/links";
import { str } from "@/lib/rows";
import { entityIds, formatValue } from "@/lib/values";
import type { Params, QueryResult } from "@/relate/types";

const MAX_ROWS = 500;
const MAX_HIGHLIGHT = 300;
const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

interface Entry {
  group: "Explorer" | "Catalogue";
  query: AppQuery;
}

function parseParams(text: string | null): Params | null {
  if (!text) return null;
  try {
    const value = JSON.parse(text) as unknown;
    return value && typeof value === "object" && !Array.isArray(value) ? (value as Params) : null;
  } catch {
    return null;
  }
}

export default function Console() {
  const { catalog } = useDataset();
  const [search, setSearch] = useSearchParams();
  const entries = useMemo<Entry[]>(
    () => [
      ...EXPLORER_QUERIES.map((query) => ({ group: "Explorer" as const, query })),
      ...catalog.map((c) => ({
        group: "Catalogue" as const,
        query: { id: c.id, title: c.title, description: c.description, statement: c.statement.trim(), params: c.params, defaults: {} },
      })),
    ],
    [catalog],
  );
  const qid = search.get("q");
  const cypher = search.get("cypher");
  const selected = cypher === null ? (entries.find((e) => e.query.id === (qid ?? EXPLORER_QUERIES[0]?.id)) ?? null) : null;
  const statement = cypher ?? selected?.query.statement ?? "";
  const params = parseParams(search.get("p")) ?? selected?.query.defaults ?? {};
  const pick = (id: string) => setSearch(id === "__free" ? { cypher: "MATCH (n)\nRETURN labels(n)[0] AS label, count(*) AS n\nORDER BY n DESC LIMIT 25" } : { q: id });

  return (
    <>
      <ViewHeader
        title="Query console"
        description="Run the explorer's own queries, the project's catalogue, or your own Cypher against the store loaded in this tab. Everything is read-only; results that name entities can be highlighted on the topology."
      />
      <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        <aside className="hidden lg:block" aria-label="Queries">
          <Card className="sticky top-6 max-h-[calc(100dvh-48px)] overflow-y-auto">
            <QueryList entries={entries} selected={selected?.query.id ?? (cypher !== null ? "__free" : null)} onPick={pick} />
          </Card>
        </aside>
        <div className="min-w-0">
          <div className="mb-3 lg:hidden">
            <Select
              label="Query"
              className="w-full"
              value={selected?.query.id ?? "__free"}
              onChange={pick}
              options={[
                ...entries.map((e) => ({ value: e.query.id, label: e.query.title, hint: e.group })),
                { value: "__free", label: "Your own Cypher" },
              ]}
            />
          </div>
          <Workbench
            key={search.toString()}
            query={selected?.query ?? null}
            initialStatement={statement}
            initialParams={params}
            onRun={(next, values) => {
              const target = new URLSearchParams();
              if (selected?.query.statement === next) target.set("q", selected.query.id);
              else target.set("cypher", next);
              if (Object.keys(values).length) target.set("p", JSON.stringify(values));
              if (target.toString() === search.toString()) return false;
              setSearch(target, { replace: true });
              return true;
            }}
          />
          <RunHistory onPick={(s, p) => setSearch({ cypher: s, ...(Object.keys(p).length ? { p: JSON.stringify(p) } : {}) })} />
        </div>
      </div>
    </>
  );
}

function QueryList({ entries, selected, onPick }: { entries: Entry[]; selected: string | null; onPick: (id: string) => void }) {
  const groups = (["Explorer", "Catalogue"] as const).map((group) => ({ group, items: entries.filter((e) => e.group === group) }));
  return (
    <nav className="flex flex-col gap-4 p-2">
      {groups.map(({ group, items }) =>
        items.length ? (
          <div key={group}>
            <p className="flex items-center gap-1.5 px-2 pt-1 pb-1.5 text-xs font-medium text-fg-3">
              {group === "Explorer" ? <SquareTerminal className="size-3.5" /> : <BookOpen className="size-3.5" />}
              {group === "Explorer" ? "Explorer queries" : "Project catalogue"}
            </p>
            <ul className="flex flex-col gap-0.5">
              {items.map(({ query }) => (
                <li key={query.id}>
                  <button
                    type="button"
                    onClick={() => onPick(query.id)}
                    aria-current={selected === query.id ? "true" : undefined}
                    className={cn(
                      "w-full cursor-pointer rounded-md px-2 py-1.5 text-left transition-colors hover:bg-surface-2",
                      selected === query.id && "bg-surface-2",
                    )}
                  >
                    <span className={cn("block truncate text-sm", selected === query.id ? "font-medium text-fg" : "text-fg-2")}>{query.title}</span>
                    <span className="block truncate font-mono text-[11px] text-fg-3">{query.id}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
      <div>
        <button
          type="button"
          onClick={() => onPick("__free")}
          aria-current={selected === "__free" ? "true" : undefined}
          className={cn(
            "w-full cursor-pointer rounded-md px-2 py-1.5 text-left text-sm text-fg-2 transition-colors hover:bg-surface-2",
            selected === "__free" && "bg-surface-2 font-medium text-fg",
          )}
        >
          Your own Cypher
        </button>
      </div>
    </nav>
  );
}

function valueKind(value: unknown): string {
  if (value === null) return "null";
  if (Array.isArray(value)) return "list";
  if (typeof value === "object") return "map";
  if (typeof value === "boolean") return "boolean";
  return typeof value === "number" ? "number" : "text";
}

interface Outcome {
  result: QueryResult | null;
  error: Error | null;
  roundTripMs: number;
}

interface WorkbenchProps {
  query: AppQuery | null;
  initialStatement: string;
  initialParams: Params;
  /** Put the run in the URL; false when the URL already says this, so run in place. */
  onRun: (statement: string, params: Params) => boolean;
}

/** Editor, parameters and results for one URL state; a new URL mounts a fresh one. */
function Workbench({ query, initialStatement, initialParams, onRun }: WorkbenchProps) {
  const { status, run, cache } = useDataset();
  const [statement, setStatement] = useState(initialStatement);
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(Object.entries(initialParams).map(([k, v]) => [k, formatParamValue(v)])),
  );
  const [running, setRunning] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const started = useRef(false);
  const names = useMemo(() => findParams(statement), [statement]);
  const params = useMemo(() => Object.fromEntries(names.map((n) => [n, parseParamValue(values[n] ?? "")])), [names, values]);

  const execute = useCallback(
    async (text: string, p: Params) => {
      setRunning(true);
      const t0 = performance.now();
      try {
        const result = await run(text, p);
        cache.record(text, p, result, null);
        setOutcome({ result, error: null, roundTripMs: performance.now() - t0 });
      } catch (err) {
        const error = err instanceof Error ? err : new Error(String(err));
        cache.record(text, p, null, error);
        setOutcome({ result: null, error, roundTripMs: performance.now() - t0 });
      } finally {
        setRunning(false);
      }
    },
    [run, cache],
  );

  useEffect(() => {
    if (status !== "ready" || started.current || !initialStatement.trim()) return;
    started.current = true;
    const initial = Object.fromEntries(findParams(initialStatement).map((n) => [n, initialParams[n] ?? ""]));
    void Promise.resolve().then(() => execute(initialStatement, initial));
  }, [status, initialStatement, initialParams, execute]);

  const submit = () => {
    if (!statement.trim() || status !== "ready") return;
    if (!onRun(statement, params)) void execute(statement, params);
  };

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 px-4 pt-4 pb-3">
        <div className="min-w-0">
          <h2 className="text-sm font-medium text-fg">{query?.title ?? "Your own Cypher"}</h2>
          <p className="mt-0.5 text-xs text-fg-3">{query?.description ?? "Any read-only statement. Writes are refused by the engine."}</p>
        </div>
        <Badge tone="neutral">
          <Lock aria-hidden />
          Read-only
        </Badge>
      </div>
      <div className="px-4">
        <CypherEditor value={statement} onChange={setStatement} onRun={submit} />
      </div>
      {names.length ? (
        <fieldset className="grid gap-3 px-4 pt-3 sm:grid-cols-2">
          <legend className="sr-only">Parameters</legend>
          {names.map((name) => (
            <label key={name} className="flex min-w-0 flex-col gap-1">
              <span className="flex items-center justify-between gap-2 text-xs">
                <span className="font-mono font-medium text-serious-text">${name}</span>
                <span className="truncate text-fg-3">
                  {query?.params[name] ? `${query.params[name]} · ` : ""}
                  {valueKind(params[name])}
                </span>
              </span>
              <input
                value={values[name] ?? ""}
                onChange={(e) => setValues((v) => ({ ...v, [name]: e.target.value }))}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    submit();
                  }
                }}
                spellCheck={false}
                placeholder="text, number, true, [list] or {map}"
                className="h-8 min-w-0 rounded-md border border-border bg-surface px-2.5 font-mono text-[13px] text-fg shadow-sm outline-none placeholder:text-fg-3 focus:border-accent focus-visible:outline-none"
              />
            </label>
          ))}
        </fieldset>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-border px-4 py-3">
        <Button variant="primary" onClick={submit} disabled={running || status !== "ready" || !statement.trim()}>
          <Play />
          {running ? "Running…" : "Run"}
          <span className="ml-1 hidden items-center gap-0.5 opacity-80 sm:inline-flex">
            <Kbd className="border-accent-fg/30 bg-transparent text-accent-fg shadow-none">{isMac ? "⌘" : "Ctrl"}</Kbd>
            <Kbd className="border-accent-fg/30 bg-transparent text-accent-fg shadow-none">↵</Kbd>
          </span>
        </Button>
        {outcome?.result ? (
          <span className="text-xs text-fg-3 tabular">
            {pluralise(outcome.result.rows.length, "row")} · <span className="font-medium text-fg-2">{formatMs(outcome.result.elapsedMs)}</span> in
            Relate · {formatMs(outcome.roundTripMs)} round trip
          </span>
        ) : status !== "ready" ? (
          <span className="text-xs text-fg-3">Waiting for the store to load…</span>
        ) : null}
      </div>
      <Results outcome={outcome} running={running} />
    </Card>
  );
}

function CypherEditor({ value, onChange, onRun }: { value: string; onChange: (v: string) => void; onRun: () => void }) {
  const pre = useRef<HTMLPreElement>(null);
  const rows = Math.min(20, Math.max(6, value.split("\n").length + 1));
  const metrics = "m-0 p-3 font-mono text-[13px] leading-5 whitespace-pre [font-variant-ligatures:none] [tab-size:2]";
  return (
    <div className="relative overflow-hidden rounded-md border border-border bg-surface-2 focus-within:border-accent">
      <pre ref={pre} aria-hidden className={cn("pointer-events-none absolute inset-0 overflow-hidden text-fg", metrics)}>
        <CypherTokens statement={`${value}\n`} />
      </pre>
      <textarea
        value={value}
        rows={rows}
        wrap="off"
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        aria-label="Cypher statement"
        onChange={(e) => onChange(e.target.value)}
        onScroll={(e) => {
          if (pre.current) {
            pre.current.scrollTop = e.currentTarget.scrollTop;
            pre.current.scrollLeft = e.currentTarget.scrollLeft;
          }
        }}
        onKeyDown={(e) => {
          if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
            e.preventDefault();
            onRun();
          }
        }}
        className={cn(
          "scrollbar-thin relative block w-full resize-y bg-transparent text-transparent caret-fg outline-none selection:bg-accent/25 focus-visible:outline-none",
          metrics,
        )}
      />
    </div>
  );
}

function Results({ outcome, running }: { outcome: Outcome | null; running: boolean }) {
  const navigate = useNavigate();
  const [copied, setCopied] = useState(false);
  const topology = useCypher(Q.topologyNodes.statement, Q.topologyNodes.defaults);
  const buildings = useCypher(Q.topologyBuildings.statement, Q.topologyBuildings.defaults);
  const known = useMemo(
    () =>
      new Set([
        ...(topology.result?.rows ?? []).flatMap((r) => (str(r.id) ? [str(r.id) ?? ""] : [])),
        ...(buildings.result?.rows ?? []).flatMap((r) => (str(r.building) ? [str(r.building) ?? ""] : [])),
      ]),
    [topology.result, buildings.result],
  );
  const result = outcome?.result;
  const ids = useMemo(() => (result ? [...entityIds(result.rows, known)] : []), [result, known]);

  if (running && !outcome) {
    return (
      <p role="status" className="flex items-center justify-center gap-2 border-t border-border px-4 py-8 type-copy-13 text-text-2">
        <LoaderCircle aria-hidden className="size-(--icon) animate-spin" />
        Running in Relate
      </p>
    );
  }
  if (!outcome) return null;
  if (outcome.error) {
    const readOnly = outcome.error.name === "ReadOnlyError" || /read[- ]?only|not allowed in a read/i.test(outcome.error.message);
    return (
      <div role="alert" className="border-t border-border px-4 py-4">
        <p className="flex items-center gap-2 text-sm font-medium text-fg">
          {readOnly ? <Lock className="size-4 text-serious-text" /> : <TriangleAlert className="size-4 text-critical-text" />}
          {readOnly ? "Refused: this explorer is read-only" : "The statement failed"}
        </p>
        <pre className="mt-2 overflow-x-auto rounded-md bg-surface-2 p-3 font-mono text-xs whitespace-pre-wrap text-fg-2">{outcome.error.message}</pre>
      </div>
    );
  }
  if (!result) return null;
  if (!result.rows.length) {
    return <EmptyState icon={Rows3} alert={false} title="No rows" body="The statement ran and matched nothing." className="border-t border-border py-8" />;
  }
  const shown = result.rows.slice(0, MAX_ROWS);
  return (
    <div className="border-t border-border">
      <div className="flex flex-wrap items-center justify-end gap-2 px-4 py-2">
        {ids.length ? (
          <Button size="sm" onClick={() => void navigate(topologyHref({ highlight: ids.slice(0, MAX_HIGHLIGHT) }))}>
            <Highlighter />
            Highlight {pluralise(Math.min(ids.length, MAX_HIGHLIGHT), "entity", "entities")} on the topology
          </Button>
        ) : null}
        <Button
          size="sm"
          variant="ghost"
          onClick={() =>
            void navigator.clipboard.writeText(JSON.stringify(result.rows, null, 2)).then(() => {
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            })
          }
        >
          {copied ? <Check /> : <Copy />}
          Copy rows as JSON
        </Button>
      </div>
      <div className="scrollbar-thin max-h-[560px] overflow-auto border-t border-border">
        <table className="w-full text-sm">
          <thead className="sticky top-0 z-10 bg-surface shadow-[0_1px_0_var(--border)]">
            <tr>
              {result.columns.map((column, i) => (
                <th key={column} scope="col" className="px-4 py-2 text-left align-bottom font-medium whitespace-nowrap">
                  <span className="block font-mono text-xs text-fg">{column}</span>
                  <span className="block text-[10px] font-normal tracking-wide text-fg-3 uppercase">{result.columnTypes[i] ?? ""}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, r) => (
              <tr key={r} className="border-t border-border hover:bg-surface-2/60">
                {result.columns.map((column) => {
                  const value = row[column];
                  const text = formatValue(value);
                  return (
                    <td
                      key={column}
                      title={text.length > 60 ? text : undefined}
                      className={cn(
                        "max-w-[420px] truncate px-4 py-1.5 align-top",
                        typeof value === "number" ? "text-right font-mono text-xs leading-5 tabular text-fg" : "text-fg",
                        value === null && "text-fg-3 italic",
                      )}
                    >
                      {text}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {result.rows.length > MAX_ROWS ? (
        <p className="border-t border-border px-4 py-2 text-xs text-fg-3">
          Showing the first {formatNumber(MAX_ROWS)} of {formatNumber(result.rows.length)} rows. Add a LIMIT to narrow it.
        </p>
      ) : null}
    </div>
  );
}

function RunHistory({ onPick }: { onPick: (statement: string, params: Params) => void }) {
  const log = useQueryLog();
  if (!log.length) return null;
  return (
    <Card className="mt-4">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 px-4 pt-3.5 pb-2">
        <h2 className="flex items-center gap-2 self-center text-sm font-medium text-fg">
          <History className="size-4 text-fg-3" aria-hidden />
          This session
        </h2>
        <span className="text-xs text-fg-3">Every statement the explorer ran, including the views&apos;</span>
      </div>
      <ul className="scrollbar-thin max-h-72 overflow-y-auto border-t border-border">
        {log.slice(0, 50).map((entry) => (
          <li key={entry.seq} className="border-b border-border last:border-b-0">
            <button
              type="button"
              onClick={() => onPick(entry.statement, entry.params)}
              className="flex w-full cursor-pointer items-center gap-3 px-4 py-2 text-left hover:bg-surface-2"
            >
              <span className={cn("size-1.5 shrink-0 rounded-full", entry.error ? "bg-critical" : "bg-good")} aria-hidden />
              <code className="min-w-0 flex-1 truncate font-mono text-xs text-fg-2">
                {entry.statement.replace(/\s+/g, " ")}
              </code>
              <span className="flex shrink-0 items-center gap-1 text-xs text-fg-3 tabular">
                {entry.error ? (
                  "failed"
                ) : (
                  <>
                    {pluralise(entry.rows ?? 0, "row")} · <Clock className="size-3" aria-hidden />
                    {formatMs(entry.elapsedMs ?? 0)}
                  </>
                )}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}
