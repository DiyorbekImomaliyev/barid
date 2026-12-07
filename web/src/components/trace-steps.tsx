import { Ban, Check, ChevronDown, ChevronRight, Play } from "lucide-react";
import { useId, useState } from "react";

import { CypherBlock, RowsTable, RunFacts, StoreQueryChip } from "@/components/query-chip";
import { Button } from "@/components/ui/button";
import { Disclosure } from "@/components/ui/popover";
import {
  checksOf,
  compareRun,
  exploreRoles,
  ranInRelate,
  ranInStore,
  searchInputOf,
  type Comparison,
  type ExploreRole,
  type RecordedAnswer,
  type Step,
} from "@/data/fields/ask";
import { copyLastDay, runOnCopy, searchCopy } from "@/data/fields/ask-graph";
import { searchDigest } from "@/data/fields/search-digest";
import { useStatements, type Read } from "@/data/fields/today";
import { cn } from "@/lib/cn";
import { dayYear, formatMs, isoDay, queryLabel } from "@/lib/format";
import { SEARCH_KINDS, searchParams, type SearchKind } from "@/lib/search";
import { isQueryId } from "@/relate/catalogue";
import type { RunResult } from "@/relate/types";

const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
const usd = (n: number) => `$${n < 0.1 ? n.toFixed(3) : n.toFixed(2)}`;
const seconds = (ms: number) => (ms < 10_000 ? `${(ms / 1000).toFixed(1)} s` : `${String(Math.round(ms / 1000))} s`);
const thousands = (n: number) => (n < 1000 ? String(n) : `${String(Math.round(n / 1000))}k`);

/** The catalogue statement a recorded search runs: the search box's, on the visitor's copy. */
const SEARCH_QUERY = "agent_search";

/** The model card that says how far a fault-cost estimate is from the twin's simulated impact. */
const ESTIMATE_CARD = "docs/model-cards/fault-cost-estimate.md";

const EXPLORE_TITLE: Record<ExploreRole, string> = { written: "Wrote its own query", refused: "Wrote a query the check refused", repaired: "Repaired the query" };

/** What a step did, in a few words. */
function stepTitle(step: Step, role: ExploreRole | undefined): string {
  if (step.kind === "query") {
    const label = queryLabel(step.query ?? "");
    return label.charAt(0).toUpperCase() + label.slice(1);
  }
  if (step.kind === "explore") return EXPLORE_TITLE[role ?? "written"];
  if (step.kind === "listing") return `Listed the checked queries${step.rows === null ? "" : ` (${String(step.rows)})`}`;
  if (step.kind === "estimate") return "Rough estimate of a fault's cost";
  if (step.kind === "search") return `Searched for “${searchInputOf(step)?.text ?? ""}”`;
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

/** How a recorded call runs again on the visitor's copy: the catalogue query, its parameters, and its digest. */
interface Rerun {
  query: string;
  params: Record<string, unknown>;
  start: () => Promise<RunResult>;
  /** The digest to compare with the recording's, or null when the run cannot make one. */
  digest: (result: RunResult) => Promise<string | null>;
}

/** A recorded call run again, now, on the visitor's copy: its rows, the engine's time and how it compares. */
function TraceRun({ step, answer, site, rerun }: { step: Step; answer: Pick<RecordedAnswer, "asOf">; site: string; rerun: Rerun | null }) {
  const statements = useStatements();
  const query = rerun?.query ?? step.query;
  const statement = query && statements.phase === "ready" ? statements.value.get(query) : undefined;
  const [run, setRun] = useState<Read<{ result: RunResult; digest: string | null; last: string | null }> | null>(null);
  const start = () => {
    if (!rerun) return;
    setRun({ phase: "loading" });
    // The worker checks the parameters against the query's declared kinds before it runs.
    Promise.all([rerun.start().then(async (result) => ({ result, digest: await rerun.digest(result) })), copyLastDay(site)]).then(
      ([{ result, digest }, last]) => {
        setRun({ phase: "ready", value: { result, digest, last } });
      },
      (error: unknown) => {
        setRun({ phase: "error", error: error instanceof Error ? error : new Error(String(error)) });
      },
    );
  };
  const done = run?.phase === "ready" ? run.value : null;
  const comparison = done && done.digest !== null ? compareRun(step, { digest: done.digest }, answer.asOf, done.last) : null;
  return (
    <div className="flex flex-col gap-2">
      {statement ? <p className="type-copy-12 text-text-2">{statement.title}</p> : null}
      {rerun === null ? null : run === null ? (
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
        <div className="flex flex-col gap-2" data-comparison={comparison ?? "unknown"}>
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
            ) : comparison === null ? (
              "These rows cannot be put in the recording's digest form, so they are not compared."
            ) : (
              `${COMPARISON.different}${step.rows === null ? "" : ` (${plural(step.rows, "row")} then)`}.`
            )}
          </p>
        </div>
      )}
      <Disclosure summary="Cypher" buttonClassName="type-copy-12">
        <div role="region" aria-label="Cypher" tabIndex={0} className="mt-1 overflow-x-auto">
          <CypherBlock id={query ?? step.name} cypher={statement?.statement ?? step.statement ?? ""} params={rerun?.params ?? step.params ?? {}} />
        </div>
      </Disclosure>
    </div>
  );
}

const value = (v: unknown): string => (Array.isArray(v) ? v.map(value).join(", ") : typeof v === "string" ? v : JSON.stringify(v));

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

const isKind = (k: string): k is SearchKind => (SEARCH_KINDS as readonly string[]).includes(k);

/**
 * How a step runs again on the copy: a catalogue query with its recorded parameters, compared by its rows' digest; a
 * search as the catalogue's `agent_search` with the recorded text turned into terms and a hash vector by the search
 * box's own functions, compared by the digest of the search tool's payload. Null for a step the copy cannot run.
 */
function rerunOf(step: Step, site: string): Rerun | null {
  if (step.decision !== "allow" || step.error !== null) return null;
  if (step.kind === "query" && step.query && isQueryId(step.query)) {
    const id = step.query;
    const params = (step.params ?? {}) as Record<string, unknown>;
    return { query: id, params, start: () => runOnCopy(site, id, params as never), digest: (r) => Promise.resolve(r.digest) };
  }
  const input = searchInputOf(step);
  if (input && (input.kinds ?? []).every(isKind)) {
    const kinds = input.kinds?.filter(isKind) ?? null;
    return {
      query: SEARCH_QUERY,
      params: searchParams(input.text, kinds, input.limit),
      start: () => searchCopy(site, input.text, input.limit, kinds).then((s) => s.run),
      digest: (r) => searchDigest(r, input.text),
    };
  }
  return null;
}

/** A free statement the model wrote: the statement itself, and why the check let it run or refused it. */
function ExploreDetail({ step }: { step: Step }) {
  return (
    <div className="flex flex-col gap-2">
      <div role="region" aria-label="The statement the model wrote" tabIndex={0} className="overflow-x-auto">
        <CypherBlock id="free read-only statement" cypher={step.statement ?? ""} params={step.params ?? {}} />
      </div>
      {step.decision === "allow" ? <p className="type-copy-12 text-text-2">Ran on the recorded store. Your copy runs checked catalogue queries only.</p> : null}
    </div>
  );
}

/**
 * A step's facts as recorded: its rows, its time and the share of the model's cost. A search records its payload as
 * one row, not its hits, so it shows no count.
 */
function factsOf(step: Step): string {
  const rows = step.error ? "error" : step.rows === null || step.kind === "search" ? null : plural(step.rows, "row");
  return [rows, step.ms === null ? null : formatMs(step.ms), step.costUsd === null ? null : usd(step.costUsd)].filter(Boolean).join(" · ");
}

function StepRow({ step, answer, site, role }: { step: Step; answer: RecordedAnswer; site: string; role: ExploreRole | undefined }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const denied = step.decision === "deny";
  const params = step.kind === "query" || step.kind === "explore" ? null : step.input;
  const rerun = rerunOf(step, site);
  return (
    <li className="flex flex-col" data-step={step.n} data-decision={step.decision} data-kind={step.kind} data-role={role}>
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
        <span className={cn("min-w-0 flex-1 truncate type-copy-13", denied ? "text-text-2" : "text-text")}>{stepTitle(step, role)}</span>
        <span className="shrink-0 type-copy-12 text-text-2 tabular" data-step-facts="">
          {factsOf(step)}
        </span>
        {open ? <ChevronDown aria-hidden className="size-(--icon-sm) shrink-0 text-text-2" /> : <ChevronRight aria-hidden className="size-(--icon-sm) shrink-0 text-text-2" />}
      </button>
      <div id={id} hidden={!open} className="mt-1 mb-3 ml-7 flex flex-col gap-2">
        {open ? (
          <>
            <p className="type-copy-12 text-text-2">
              {step.query ? <span className="mr-1 type-mono-12 text-text">{step.query}</span> : null}
              {decisionWords(step)}
            </p>
            {step.error ? <p className="type-copy-12 text-text">{step.error}</p> : null}
            {params && Object.keys(params).length ? <ToolInput input={params} /> : null}
            {step.listing ? <p className="type-copy-12 text-text-2">{step.listing.map(queryLabel).join(" · ")}</p> : null}
            {step.kind === "estimate" ? (
              <p className="type-copy-12 text-text-2" data-estimate-card="">
                A screening estimate, not a measurement: how rough it is, in <span className="type-mono-12 text-text">{ESTIMATE_CARD}</span>.
              </p>
            ) : null}
            {step.kind === "explore" ? <ExploreDetail step={step} /> : null}
            {step.kind === "query" && ranInStore(step) ? (
              <>
                {step.params && Object.keys(step.params).length ? <ToolInput input={step.params} /> : null}
                <TraceRun step={step} answer={answer} site={site} rerun={rerun} />
              </>
            ) : null}
            {step.kind === "search" && rerun ? <TraceRun step={step} answer={answer} site={site} rerun={rerun} /> : null}
          </>
        ) : null}
      </div>
    </li>
  );
}

/** The session's totals: what the model cost and how long it worked, and the statements it ran in Relate. */
export function UsageLine({ answer }: { answer: RecordedAnswer }) {
  const { usage } = answer;
  const queries = answer.steps.filter(ranInRelate);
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
  const roles = exploreRoles(answer.steps);
  return (
    <Disclosure summary={`Show your work · ${plural(answer.steps.length, "step")} · ${seconds(answer.usage.durationMs)}`} buttonClassName="type-label-13 text-text-2">
      <div className="mt-2 flex flex-col gap-2">
        <ol aria-label="Steps" className="flex flex-col border-l border-border pl-3">
          {answer.steps.map((step) => (
            <StepRow key={step.n} step={step} answer={answer} site={site} role={roles.get(step.n)} />
          ))}
        </ol>
      </div>
    </Disclosure>
  );
}

/**
 * Explore, for a session that wrote its own Cypher: each query the model wrote, the check that refused it in Relate's
 * own words, and the repaired query that ran. Shown only where the session has free statements.
 */
export function ExploreTrail({ answer }: { answer: RecordedAnswer }) {
  const roles = exploreRoles(answer.steps);
  const free = answer.steps.filter((s) => roles.has(s.n));
  if (!free.length) return null;
  const refused = free.filter((s) => roles.get(s.n) === "refused").length;
  const repaired = free.filter((s) => roles.get(s.n) === "repaired").length;
  const summary = `Wrote its own Cypher · ${plural(free.length, "query", "queries")}${refused ? ` · ${String(refused)} refused, ${String(repaired)} repaired` : ""}`;
  return (
    <Disclosure summary={summary} buttonClassName="type-label-13 text-text-2">
      <ol aria-label="Explore" data-explore="" className="mt-2 flex flex-col gap-3 border-l border-border pl-3">
        {free.map((s) => (
          <li key={s.n} className="flex flex-col gap-1.5" data-explore-step={roles.get(s.n)}>
            <p className="flex items-center gap-1.5 type-label-12 text-text-2">
              {s.decision === "deny" ? <Ban aria-hidden className="size-(--icon-sm) text-fault-fg" /> : <Check aria-hidden className="size-(--icon-sm)" />}
              {EXPLORE_TITLE[roles.get(s.n) ?? "written"]}
              {s.rows === null ? "" : ` · ${plural(s.rows, "row")}`}
            </p>
            <pre className="rounded-(--radius-sm) bg-bg p-3 type-mono-12 whitespace-pre-wrap wrap-break-word text-text-2">{s.statement}</pre>
            {s.decision === "deny" ? (
              <p className="type-copy-12 text-pretty text-text" data-refusal="">
                {s.reason}
              </p>
            ) : null}
          </li>
        ))}
      </ol>
    </Disclosure>
  );
}

/** "Evidence · N checks": the queries the findings cite, each run on the visitor's copy when opened. */
export function Evidence({ answer }: { answer: RecordedAnswer }) {
  const checks = checksOf(answer);
  if (!checks.length) return null;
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
