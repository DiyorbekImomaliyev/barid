import { Ban, Check, ChevronDown, ChevronRight, Play } from "lucide-react";
import { useId, useState } from "react";

import { CypherBlock, RowsTable, RunFacts, StoreQueryChip } from "@/components/query-chip";
import { Button } from "@/components/ui/button";
import { Disclosure } from "@/components/ui/popover";
import { checksOf, compareRun, ranInStore, type Comparison, type RecordedAnswer, type Step } from "@/data/fields/ask";
import { copyLastDay, runOnCopy } from "@/data/fields/ask-graph";
import { useStatements, type Read } from "@/data/fields/today";
import { cn } from "@/lib/cn";
import { dayYear, formatMs, isoDay, queryLabel } from "@/lib/format";
import { isQueryId } from "@/relate/catalogue";
import type { RunResult } from "@/relate/types";

const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
const usd = (n: number) => `$${n < 0.1 ? n.toFixed(3) : n.toFixed(2)}`;
const seconds = (ms: number) => (ms < 10_000 ? `${(ms / 1000).toFixed(1)} s` : `${String(Math.round(ms / 1000))} s`);
const thousands = (n: number) => (n < 1000 ? String(n) : `${String(Math.round(n / 1000))}k`);

/** What a step did, in a few words. */
function stepTitle(step: Step): string {
  if (step.kind === "query") {
    const label = queryLabel(step.query ?? "");
    return label.charAt(0).toUpperCase() + label.slice(1);
  }
  if (step.kind === "explore") return "Free read-only query";
  if (step.kind === "listing") return `Listed the checked queries${step.rows === null ? "" : ` (${String(step.rows)})`}`;
  if (step.kind === "estimate") return "Estimated a saving";
  if (step.kind === "search") return `Searched for “${typeof step.input.text === "string" ? step.input.text : ""}”`;
  if (step.kind === "schema") return "Read the graph's schema";
  return step.name;
}

/** The guard's decision as a person reads it. */
function decisionWords(step: Step): string {
  const why = step.reason.replace(/^catalogue entry \S+$/, "a checked catalogue query").replace(/^read-only tool$/, "a read-only tool");
  return `${step.decision === "allow" ? "Allowed" : "Refused"}${why ? `: ${why}` : ""}`;
}

const COMPARISON: Record<Comparison, string> = {
  same: "Matches the recording",
  later: "",
  different: "Different rows from the recording",
};

/** A recorded call's query run again, now, on the visitor's copy: its rows, the engine's time and how it compares. */
export function TraceQuery({ step, answer, site }: { step: Step; answer: Pick<RecordedAnswer, "asOf">; site: string }) {
  const statements = useStatements();
  const statement = step.query && statements.phase === "ready" ? statements.value.get(step.query) : undefined;
  const [run, setRun] = useState<Read<{ result: RunResult; last: string | null }> | null>(null);
  const query = step.query;
  const start = () => {
    if (!query || !isQueryId(query)) {
      setRun({ phase: "error", error: new Error("This call is not a catalogue query, so it cannot run again here.") });
      return;
    }
    setRun({ phase: "loading" });
    // The worker checks the recorded parameters against the query's declared kinds before it runs.
    Promise.all([runOnCopy(site, query, (step.params ?? {}) as never), copyLastDay(site)]).then(
      ([result, last]) => {
        setRun({ phase: "ready", value: { result, last } });
      },
      (error: unknown) => {
        setRun({ phase: "error", error: error instanceof Error ? error : new Error(String(error)) });
      },
    );
  };
  const comparison = run?.phase === "ready" ? compareRun(step, run.value.result, answer.asOf, run.value.last) : null;
  return (
    <div className="flex flex-col gap-2">
      {statement ? <p className="type-copy-12 text-text-2">{statement.title}</p> : null}
      {step.params && Object.keys(step.params).length ? <ToolInput input={step.params} /> : null}
      {run === null ? (
        <Button size="sm" variant="secondary" className="self-start" icon={<Play aria-hidden className="size-(--icon-sm)" />} onClick={start}>
          Run on your copy
        </Button>
      ) : run.phase === "loading" ? (
        <p role="status" className="type-copy-12 text-text-2">
          Running on your copy…
        </p>
      ) : run.phase === "error" ? (
        <p role="alert" className="type-copy-12 text-text">
          {run.error.message}
        </p>
      ) : (
        <div className="flex flex-col gap-2" data-comparison={comparison ?? undefined}>
          {/* `data-agent-text`: the copy's rows, quoted as read. */}
          <div data-agent-text="" role="region" aria-label="Rows from your copy" tabIndex={0} className="max-h-64 overflow-auto rounded-(--radius-sm) border border-border-subtle">
            <RowsTable columns={run.value.result.columns} rows={run.value.result.rows} />
          </div>
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 type-copy-12 text-text-2">
            <RunFacts run={run.value.result} />
          </p>
          <p className="type-copy-12 text-text-2">
            {comparison === "same" ? (
              <span className="inline-flex items-center gap-1">
                <Check aria-hidden className="size-(--icon-sm) text-ok-fg" />
                {COMPARISON.same}
              </span>
            ) : comparison === "later" && run.value.last && answer.asOf ? (
              `Your copy holds data to ${dayYear(isoDay(run.value.last))}; the recording read data to ${dayYear(isoDay(answer.asOf))}, so the rows differ.`
            ) : (
              `${COMPARISON.different}${step.rows === null ? "" : ` (${plural(step.rows, "row")} then)`}.`
            )}
          </p>
        </div>
      )}
      <Disclosure summary="Cypher" buttonClassName="type-copy-12">
        <div className="mt-1 overflow-x-auto">
          <CypherBlock id={query ?? step.name} cypher={statement?.statement ?? step.statement ?? ""} params={step.params ?? {}} />
        </div>
      </Disclosure>
    </div>
  );
}

const value =(v: unknown): string => (Array.isArray(v) ? v.map(value).join(", ") : typeof v === "string" ? v : JSON.stringify(v));

/** What the model passed to one of Barid's own tools, as written. */
function ToolInput({ input }: { input: Readonly<Record<string, unknown>> }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 type-mono-12">
      {Object.entries(input).map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-accent">{k}</dt>
          <dd className="break-all text-text-2">{value(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function StepRow({ step, answer, site }: { step: Step; answer: RecordedAnswer; site: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const denied = step.decision === "deny";
  const params = step.kind === "query" || step.kind === "explore" ? null : step.input;
  return (
    <li className="flex flex-col" data-step={step.n} data-decision={step.decision}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => {
          setOpen((o) => !o);
        }}
        className="-mx-1 flex min-h-7 items-center gap-2 rounded-(--radius-sm) px-1 text-left hover:bg-hover"
      >
        {denied ? <Ban aria-label="Refused" className="size-(--icon-sm) shrink-0 text-fault-fg" /> : <Check aria-label="Allowed" className="size-(--icon-sm) shrink-0 text-text-2" />}
        <span className="w-5 shrink-0 type-copy-12 text-text-2 tabular">{step.n}</span>
        <span className={cn("min-w-0 flex-1 truncate type-copy-13", denied ? "text-text-2" : "text-text")}>{stepTitle(step)}</span>
        <span className="shrink-0 type-copy-12 text-text-2 tabular">
          {step.rows === null ? (step.error ? "error" : "") : plural(step.rows, "row")}
          {step.ms === null ? "" : ` · ${formatMs(step.ms)}`}
          {step.costUsd === null ? "" : ` · ${usd(step.costUsd)}`}
        </span>
        {open ? <ChevronDown aria-hidden className="size-(--icon-sm) shrink-0 text-text-2" /> : <ChevronRight aria-hidden className="size-(--icon-sm) shrink-0 text-text-2" />}
      </button>
      <div id={id} hidden={!open} className="mt-1 mb-3 ml-7 flex flex-col gap-2">
        {open ? (
          <>
            <p className="type-copy-12 text-text-2">{decisionWords(step)}</p>
            {step.error ? <p className="type-copy-12 text-text">{step.error}</p> : null}
            {params && Object.keys(params).length ? <ToolInput input={params} /> : null}
            {step.listing ? <p className="type-copy-12 text-text-2">{step.listing.map(queryLabel).join(" · ")}</p> : null}
            {ranInStore(step) ? <TraceQuery step={step} answer={answer} site={site} /> : null}
          </>
        ) : null}
      </div>
    </li>
  );
}

/** The session's totals: what the model cost and how long it worked, and the queries it ran in Relate. */
export function UsageLine({ answer }: { answer: RecordedAnswer }) {
  const { usage } = answer;
  const queries = answer.steps.filter(ranInStore);
  const tokens = usage.inputTokens + usage.outputTokens + usage.cacheReadTokens + usage.cacheWriteTokens;
  const timed = queries.every((s) => s.ms !== null) && queries.length > 0;
  const relateMs = queries.reduce((sum, s) => sum + (s.ms ?? 0), 0);
  return (
    <p className="type-copy-12 text-text-2" data-usage="">
      {usage.costUsd === null ? "" : `AI cost ${usd(usage.costUsd)} · `}
      {thousands(tokens)} tokens · {plural(usage.turns, "turn")} · {plural(queries.length, "query", "queries")}
      {timed ? `, ${formatMs(relateMs)} in Relate` : " in Relate"}
    </p>
  );
}

/** "Show your work": every call of the recorded session in order, with the guard's decision, and what it cost. */
export function ShowYourWork({ answer, site }: { answer: RecordedAnswer; site: string }) {
  return (
    <Disclosure summary={`Show your work · ${plural(answer.steps.length, "step")} · ${seconds(answer.usage.durationMs)}`} buttonClassName="type-label-13 text-text-2">
      <div className="mt-2 flex flex-col gap-2">
        <ol aria-label="Steps" className="flex flex-col border-l border-border pl-3">
          {answer.steps.map((step) => (
            <StepRow key={step.n} step={step} answer={answer} site={site} />
          ))}
        </ol>
      </div>
    </Disclosure>
  );
}

/** "Evidence · N checks": the queries the findings cite, each run on the visitor's copy when opened. */
export function Evidence({ answer }: { answer: RecordedAnswer }) {
  const checks = checksOf(answer);
  return (
    <Disclosure summary={`Evidence · ${plural(checks.length, "check")}`} buttonClassName="type-label-13 text-text-2">
      <ol className="mt-2 flex flex-col gap-1 border-l border-border pl-3">
        {checks.map((s) => (
          <li key={s.n} className="flex min-h-7 items-center gap-2">
            <Check aria-label="Done" className="size-(--icon-sm) shrink-0 text-text-2" />
            <StoreQueryChip query={s.query ?? ""} params={(s.params ?? {}) as Record<string, unknown>} label={queryLabel(s.query ?? "")} />
            <span className="type-copy-12 text-text-2 tabular">{s.rows === null ? "" : `${plural(s.rows, "row")} recorded`}</span>
          </li>
        ))}
      </ol>
    </Disclosure>
  );
}
