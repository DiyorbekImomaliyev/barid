import { CircleAlert, MessageSquareText } from "lucide-react";

import { setAskQuery, showAnswer, showSubject, type Subject } from "@/components/ask-store";
import { StoreQueryChip } from "@/components/query-chip";
import { Skeleton } from "@/components/ui/states";
import type { RecordedAnswer } from "@/data/fields/ask";
import { kindLabel, useSearch } from "@/data/fields/ask-graph";
import { formatMs } from "@/lib/format";
import { sharedWords, type SearchHit } from "@/lib/search";

const RESULTS = 10;
const QUESTIONS = 2;

const kindOf = (hit: Pick<SearchHit, "kind" | "label">) => kindLabel(hit.kind, hit.label);

function open(site: string, hit: SearchHit) {
  // A rule checks equipment and serves nothing: its findings say more than its graph. A note says more about what
  // it is about.
  if (hit.kind === "rule" || hit.kind === "note") {
    setAskQuery(site, hit.kind === "rule" ? hit.id : (hit.about ?? hit.title));
    return;
  }
  const subject: Subject = { id: hit.id, kind: hit.kind as Subject["kind"], title: hit.title, label: hit.label };
  showSubject(site, subject);
}

/** The line under a hit's title: a unit's or a room's tag when its name is not the tag, and where it is. */
function placeOf(hit: SearchHit): string {
  const tag = (hit.kind === "equipment" || hit.kind === "room") && hit.id !== hit.title ? hit.id : null;
  return [tag, hit.floor ?? hit.building].filter(Boolean).join(" · ");
}

/** The recorded questions that share a word with the search, those sharing more first. */
function askedLike(query: string, answers: readonly RecordedAnswer[]): RecordedAnswer[] {
  return answers
    .map((a, i) => ({ a, i, shared: sharedWords(query, a.question) }))
    .filter((q) => q.shared > 0)
    .sort((x, y) => y.shared - x.shared || x.i - y.i)
    .slice(0, QUESTIONS)
    .map((q) => q.a);
}

/**
 * One search over the site's rooms, equipment, findings, cards, rules and notes, run by Relate on the visitor's copy
 * as the agent's `search` tool runs it on the store: `agent_search`, full-text and vector search fused in one
 * statement. Recorded answers whose question shares a word come first.
 */
export function SearchResults({ site, query, answers }: { site: string; query: string; answers: readonly RecordedAnswer[] }) {
  const { read, latest, preparing } = useSearch(site, query, RESULTS);
  const found = read.phase === "ready" ? read.value : latest;
  const questions = askedLike(query, answers);
  return (
    <section aria-label="Search results" className="flex flex-col gap-3" data-section="search">
      {questions.length ? (
        <div className="flex flex-col gap-1">
          <h4 className="type-label-12 text-text-2">Recorded answers</h4>
          <ul className="flex flex-col">
            {questions.map((q) => (
              <li key={q.id}>
                <button
                  type="button"
                  onClick={() => {
                    showAnswer(site, q.id);
                  }}
                  className="-mx-1 flex w-full items-start gap-2 rounded-(--radius-sm) px-1 py-1 text-left hover:bg-hover"
                >
                  <MessageSquareText aria-hidden className="mt-0.5 size-(--icon-sm) shrink-0 text-accent" />
                  <span data-agent-text="" className="line-clamp-2 type-copy-13 text-text">
                    {q.question}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {read.phase === "error" ? (
        <p role="alert" className="flex items-start gap-2 type-copy-13 text-text">
          <CircleAlert aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
          {read.error.message}
        </p>
      ) : !found && preparing ? (
        <p role="status" data-search-state="preparing" className="type-copy-13 text-text-2">
          Preparing search…
        </p>
      ) : !found ? (
        <div className="flex flex-col gap-2" role="status" aria-label="Reading the graph to search">
          <Skeleton className="w-3/4" />
          <Skeleton className="w-2/3" />
          <Skeleton className="w-1/2" />
        </div>
      ) : !found.hits.length ? (
        <p className="type-copy-13 text-text-2">Nothing in the graph matches &ldquo;{query}&rdquo;.</p>
      ) : (
        <div className="flex flex-col gap-1" aria-busy={read.phase === "loading"}>
          <h4 className="type-label-12 text-text-2">In the graph</h4>
          <ul className="flex flex-col">
            {found.hits.map((hit) => {
              const place = placeOf(hit);
              return (
                <li key={hit.id}>
                  <button
                    type="button"
                    title={hit.id}
                    data-hit={hit.id}
                    onClick={() => {
                      open(site, hit);
                    }}
                    className="-mx-1 grid w-full grid-cols-[5.5rem_1fr] items-baseline gap-x-2 rounded-(--radius-sm) px-1 py-1.5 text-left hover:bg-hover"
                  >
                    <span className="truncate type-copy-12 text-text-2">{kindOf(hit)}</span>
                    <span className="flex min-w-0 flex-col">
                      <span className="line-clamp-2 type-copy-13 text-text">{hit.title}</span>
                      {place ? <span className="truncate type-copy-12 text-text-2">{place}</span> : null}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="mt-1 flex flex-wrap items-center justify-between gap-2">
            <p className="type-copy-12 text-text-2 tabular" data-search-ms={found.run.ms.toFixed(3)}>
              Full-text + vector, fused in Relate · {formatMs(found.run.ms)}
            </p>
            <StoreQueryChip query="agent_search" params={found.params} label="Search" run={found.run} />
          </div>
        </div>
      )}
    </section>
  );
}
