import { useEffect, useRef } from "react";

import { CypherBlock, RowsTable, RunFacts } from "@/components/query-chip";
import { KIND_WORD, type PathStep } from "@/data/fields/today";
import { stepFact } from "@/data/fields/today-path";
import { cn } from "@/lib/cn";
import type { RunResult } from "@/relate/types";

/** The step kinds in the words the product uses for them; any other kind reads as `KIND_WORD` has it. */
const STEP_WORD: Readonly<Record<string, string>> = {
  FCU: "Fan coil",
  MAU: "Fresh-air unit",
  Rule: "Rule",
  Finding: "Finding",
};

/** The steps whose ids are short tags a reader uses: the plant, stations, units, air boxes, room groups and rooms. */
const TAGGED = new Set(["CoolingPlant", "ETS", "AHU", "FCU", "MAU", "VAV", "Zone", "Rooms", "Collection"]);

/**
 * "Why": the numbered steps from the cooling plant to the rooms, then the rule and what it found, each with one fact
 * from the store; a step's short tags are in its tooltip and in the query's rows. Hover or focus lights the step in
 * the model.
 */
export function EvidencePath({
  steps,
  active,
  playing,
  onHover,
}: {
  steps: readonly PathStep[];
  active: number | null;
  playing: number | null;
  onHover: (step: number | null) => void;
}) {
  const list = useRef<HTMLOListElement>(null);
  // While playing, the list follows the model.
  useEffect(() => {
    if (playing === null) return;
    list.current?.querySelector(`[data-hop="${String(playing)}"]`)?.scrollIntoView({
      block: "nearest",
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
  }, [playing]);
  return (
    <ol ref={list} className="flex flex-col" aria-label="Why: the path from the cooling plant to the rooms">
      {steps.map((s, i) => (
        <li
          key={s.step}
          tabIndex={0}
          data-hop={s.step}
          aria-current={active === s.step ? "step" : undefined}
          onMouseEnter={() => {
            onHover(s.step);
          }}
          onMouseLeave={() => {
            onHover(null);
          }}
          onFocus={() => {
            onHover(s.step);
          }}
          onBlur={() => {
            onHover(null);
          }}
          className={cn("relative flex gap-3 rounded-(--radius-md) px-2 py-2", active === s.step ? "bg-accent-subtle" : "hover:bg-hover")}
        >
          {i < steps.length - 1 ? <span aria-hidden className="absolute top-8 -bottom-2 left-[calc(var(--space-unit)*2+var(--hop)/2)] w-px bg-accent" /> : null}
          <span className="relative z-10 inline-flex size-(--hop) shrink-0 items-center justify-center rounded-(--radius-full) border-2 border-accent bg-bg type-label-12 tabular text-text">
            {s.step}
          </span>
          <div className="flex min-w-0 flex-col gap-0.5">
            {/* The list says the route; the step being read (hovered, focused or played) says its name and one fact from the
                store. Rooms, units and the plant keep their short tags in the tooltip; a long id stays in the query's rows. */}
            <p
              className="type-label-13 text-text"
              title={TAGGED.has(s.kind) ? (s.ids.length > 3 ? `${s.ids.slice(0, 3).join(", ")} +${String(s.ids.length - 3)}` : s.ids.join(", ")) : undefined}
            >
              {STEP_WORD[s.kind] ?? KIND_WORD[s.kind] ?? s.kind}
              {s.name ? <span className={active === s.step ? "" : "sr-only"}>: {s.name}</span> : null}
            </p>
            <p className={cn("type-copy-12 text-text-2", active === s.step ? "" : "sr-only")}>{stepFact(s)}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}

/** "Show why": the catalogue query behind the path, its rows, the time it took and the digest of its rows. */
export function ShowWhy({ run, statement, params }: { run: RunResult; statement: string; params: Record<string, unknown> }) {
  return (
    <section aria-label="The query behind the path" className="flex flex-col overflow-hidden rounded-(--radius-md) border border-border bg-surface">
      {/* Each scrolling part takes focus, so a keyboard can scroll it. */}
      <div role="group" aria-label="The query" tabIndex={0} className="max-h-(--popover-max-h) overflow-auto p-4">
        <CypherBlock id={run.id} cypher={statement} params={params} />
      </div>
      <div role="group" aria-label="Its rows" tabIndex={0} className="max-h-64 overflow-auto border-t border-border-subtle">
        <RowsTable columns={run.columns} rows={run.rows} />
      </div>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-border-subtle px-4 py-2.5 type-copy-12 text-text-2">
        Run on your copy: <RunFacts run={run} />
      </p>
    </section>
  );
}
