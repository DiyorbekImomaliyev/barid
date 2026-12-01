import { ArrowUp, Bot, Check, CircleAlert, X } from "lucide-react";
import { useState, type ReactNode } from "react";

import { AgentText } from "@/components/agent-text";
import { FindingCard, ReviewButton } from "@/components/finding-card";
import { QueryChip, StoreQueryChip } from "@/components/query-chip";
import { Disclosure } from "@/components/ui/popover";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import type { CampusState } from "@/data/campus";
import { useJudgment, type ExploreFinding } from "@/data/explore";
import type { Finding } from "@/data/model";
import type { Names } from "@/data/names";
import { queryLabel } from "@/lib/format";
import { cn } from "@/lib/cn";

function ContextChip({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex h-6 items-center gap-1 rounded-(--radius-sm) bg-overlay pr-1 pl-2 type-label-12 text-text">
      {children}
      <button
        type="button"
        aria-label="Remove from context"
        className="inline-flex size-4 items-center justify-center rounded-(--radius-sm) text-text-3 hover:text-text"
      >
        <X aria-hidden className="size-(--icon-sm)" />
      </button>
    </span>
  );
}

/** The first sentence of the agent's answer: the panel opens on it. */
function firstSentence(text: string): string {
  const m = /^(.+?[.!?])(\s|$)/.exec(text);
  return m?.[1] ?? text;
}

export interface Suggestion {
  q: string;
  pick: () => void;
}

/**
 * The question, then one bold answer line and the finding's row with
 * its one verb; the full answer, the evidence and the model fold behind one click each.
 */
export function AgentPanel({
  cs,
  finding,
  state = "ready",
  onZone,
  context,
  suggestions,
  onBack,
  note,
}: {
  cs: CampusState;
  finding: Finding | undefined;
  state?: "ready" | "empty" | "error";
  onZone?: (id: string) => void;
  /** The context chip when no finding is in view ("QA-DOH Campus", "Hotel tower"). */
  context?: string;
  /** Recorded questions to open when no finding is in view. */
  suggestions?: Suggestion[];
  /** Back to the questions, when the conversation was opened from one. */
  onBack?: (() => void) | undefined;
  /** One line under the questions (the hotel has none recorded). */
  note?: string;
}) {
  const { data, names } = cs;
  const empty = state === "empty" || !finding;
  const j = finding?.judgment;
  const where = context ?? "QA-DOH Campus";
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-border-subtle px-4 py-2">
        <span className="mr-1 type-copy-12 text-text-2">Context</span>
        {finding && !empty ? (
          <>
            <ContextChip>
              {names.building(finding.building)}
              {finding.floors.length ? `, ${names.floor(finding.floors[finding.floors.length - 1] ?? "").toLowerCase()}` : ""}
            </ContextChip>
          </>
        ) : (
          <ContextChip>{where}</ContextChip>
        )}
        {onBack && finding ? (
          <button
            type="button"
            onClick={onBack}
            className="ml-auto inline-flex h-6 items-center rounded-(--radius-sm) px-1.5 type-label-12 text-text-2 hover:bg-hover hover:text-text"
          >
            Other questions
          </button>
        ) : null}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4" tabIndex={0} aria-label="Conversation">
        {empty ? (
          <div className="flex h-full flex-col justify-end gap-3">
            <p className="type-copy-13 text-text-2">{suggestions?.length ? "Questions Barid has answered" : (note ?? "Ask about this building.")}</p>
            {suggestions?.length ? (
              <div className="flex flex-col items-start gap-2">
                {suggestions.map((s) => (
                  <button
                    key={s.q}
                    type="button"
                    onClick={s.pick}
                    className="rounded-(--radius-md) border border-border px-3 py-1.5 text-left type-copy-13 text-text hover:border-border-strong hover:bg-hover"
                  >
                    {s.q}
                  </button>
                ))}
              </div>
            ) : null}
            {suggestions?.length && note ? <p className="type-copy-12 text-text-2">{note}</p> : null}
          </div>
        ) : state === "error" && j ? (
          <div className="flex flex-col gap-4">
            <div data-agent-text="" className="ml-auto max-w-(--bubble-max) rounded-(--radius-md) bg-raised px-3 py-2 type-copy-14 text-text">
              {j.question}
            </div>
            <div role="alert" className="flex items-start gap-2 rounded-(--radius-md) border border-border px-3 py-2">
              <CircleAlert aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
              <div className="flex flex-1 flex-col gap-2">
                <p className="type-copy-13 text-text">The agent stopped: a query timed out after 5 s. Nothing was changed.</p>
                <Button variant="secondary" size="sm" className="self-start">
                  Try again
                </Button>
              </div>
            </div>
          </div>
        ) : j ? (
          <div className="flex flex-col gap-4">
            <div data-agent-text="" className="ml-auto max-w-(--bubble-max) rounded-(--radius-md) bg-raised px-3 py-2 type-copy-14 text-text">
              {j.question}
            </div>
            <div className="flex flex-col gap-3">
              <div className="flex items-center gap-2 type-label-12 text-text-2">
                <span className="inline-flex size-5 items-center justify-center rounded-(--radius-full) bg-accent-subtle text-accent">
                  <Bot aria-hidden className="size-(--icon-sm)" />
                </span>
                Barid
              </div>
              <AgentText cs={cs} text={firstSentence(j.claim)} onZone={onZone} showRaw={false} strong />
              <FindingCard finding={finding} cs={cs} variant="row" selected actions={<ReviewButton id={finding.id} size="sm" />} />
              <Disclosure summary="Full answer" buttonClassName="type-label-13 text-text-2">
                <div className="mt-2 flex flex-col gap-2">
                  <AgentText cs={cs} text={j.claim} onZone={onZone} small />
                  <p className="type-copy-12 text-text-2">
                    {j.model} · confidence {Math.round(j.confidence * 100)}&nbsp;% · every number from the checks below
                  </p>
                </div>
              </Disclosure>
              <Disclosure summary={`Evidence · ${String(finding.runs.length)} checks`} buttonClassName="type-label-13 text-text-2">
                <ol className="mt-2 flex flex-col gap-1 border-l border-border pl-3">
                  {finding.runs.map((r) => (
                    <li key={r.id} className="flex h-7 items-center gap-2">
                      <Check aria-label="Done" className="size-(--icon-sm) text-text-2" />
                      <QueryChip run={r} def={data.evidence.queries[r.query]} />
                    </li>
                  ))}
                </ol>
              </Disclosure>
            </div>
          </div>
        ) : null}
      </div>
      <AskComposer about={finding ? names.building(finding.building) : where} />
    </div>
  );
}

/**
 * Questions on Explore, from the store: what the agent was asked about the selected card, its answer and the checks
 * behind it, read on the visitor's copy (`agent_judgment_trace`). The claim is quoted as the store holds it.
 */
export function StoreQuestions({ finding, names }: { finding: ExploreFinding | null; names: Names }) {
  const read = useJudgment(finding?.item.card.judgment ?? null);
  const trace = read.phase === "ready" ? read.value : null;
  const where = finding ? `${names.building(finding.building ?? "")}${finding.floors[0] ? `, ${names.floor(finding.floors[0]).toLowerCase()}` : ""}` : "QA-DOH Campus";
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-border-subtle px-4 py-2">
        <span className="mr-1 type-copy-12 text-text-2">Context</span>
        <ContextChip>{where}</ContextChip>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4" tabIndex={0} aria-label="Conversation">
        {!finding ? (
          <p className="flex h-full items-end type-copy-13 text-text-2">Select a finding to see what Barid was asked.</p>
        ) : read.phase === "loading" ? (
          <p role="status" className="type-copy-13 text-text-2">
            Reading the judgment…
          </p>
        ) : read.phase === "error" ? (
          <p role="alert" className="flex items-start gap-2 type-copy-13 text-text">
            <CircleAlert aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
            {read.error.message} Nothing was changed.
          </p>
        ) : !trace ? (
          <p className="type-copy-13 text-text-2">Barid has not written a judgment for this finding.</p>
        ) : (
          <div className="flex flex-col gap-4">
            {trace.question ? (
              <div data-agent-text="" className="ml-auto max-w-(--bubble-max) rounded-(--radius-md) bg-raised px-3 py-2 type-copy-14 text-text">
                {trace.question}
              </div>
            ) : null}
            <div className="flex flex-col gap-3">
              <div className="flex items-center gap-2 type-label-12 text-text-2">
                <span className="inline-flex size-5 items-center justify-center rounded-(--radius-full) bg-accent-subtle text-accent">
                  <Bot aria-hidden className="size-(--icon-sm)" />
                </span>
                Barid
              </div>
              <p data-agent-text="" className="type-label-14 text-text">
                {firstSentence(trace.claim)}
              </p>
              <Disclosure summary="Full answer" buttonClassName="type-label-13 text-text-2">
                <div className="mt-2 flex flex-col gap-2">
                  <p data-agent-text="" className="type-copy-13 text-text">
                    {trace.claim}
                  </p>
                  <p className="type-copy-12 text-text-2">
                    {trace.model ? `${trace.model} · ` : ""}confidence {Math.round(trace.confidence * 100)}&nbsp;% · every number from the checks below
                  </p>
                </div>
              </Disclosure>
              <Disclosure summary={`Evidence · ${String(trace.runs.length)} checks`} buttonClassName="type-label-13 text-text-2">
                <ol className="mt-2 flex flex-col gap-1 border-l border-border pl-3">
                  {trace.runs.map((r) => (
                    <li key={r.id} className="flex h-7 items-center gap-2">
                      <Check aria-label="Done" className="size-(--icon-sm) text-text-2" />
                      <StoreQueryChip query={r.query} params={r.params} label={queryLabel(r.query)} />
                    </li>
                  ))}
                </ol>
              </Disclosure>
            </div>
          </div>
        )}
      </div>
      <AskComposer about={finding ? names.building(finding.building ?? "") : "QA-DOH Campus"} />
    </div>
  );
}

/** The question box under a conversation, with its answer mode. */
export function AskComposer({ about }: { about: string }) {
  const [mode, setMode] = useState<"checked" | "explore">("checked");
  return (
    <div className="shrink-0 border-t border-border-subtle p-3">
      <Segmented
        label="Answer mode"
        value={mode}
        onChange={setMode}
        className="mb-2"
        items={[
          { value: "checked", label: "Checked data" },
          { value: "explore", label: "Free search" },
        ]}
      />
      <div
        className={cn(
          "flex items-end gap-2 rounded-(--radius-md) border border-border-strong bg-surface p-2",
          mode === "explore" && "border-l-2 border-l-waste-fg",
        )}
      >
        <textarea
          rows={2}
          aria-label={`Ask about ${about}`}
          placeholder={`Ask about ${about}`}
          className="min-h-10 flex-1 resize-none bg-transparent type-copy-14 text-text outline-none placeholder:text-text-3"
        />
        <button
          type="button"
          aria-label="Send"
          className="inline-flex size-(--control) items-center justify-center rounded-(--radius-md) bg-accent-solid text-on-solid hover:bg-accent-solid-hover"
        >
          <ArrowUp aria-hidden className="size-(--icon)" />
        </button>
      </div>
    </div>
  );
}
