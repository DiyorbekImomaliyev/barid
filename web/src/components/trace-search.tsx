import { CircleAlert, MessageSquareText } from "lucide-react";
import { useMemo } from "react";

import { setAskQuery, showAnswer, showSubject, type Subject } from "@/components/ask-store";
import { Skeleton } from "@/components/ui/states";
import type { RecordedAnswer } from "@/data/fields/ask";
import { answerIndex, kindLabel, searchIndex, timedSearch, usePromise } from "@/data/fields/ask-graph";
import { formatMs } from "@/lib/format";
import type { SearchHit } from "@/lib/search";

const RESULTS = 10;

const kindOf = (hit: Pick<SearchHit, "kind" | "label">) => kindLabel(hit.kind, hit.label);

function open(site: string, hit: SearchHit) {
  // A rule checks equipment and serves nothing: its findings say more than its graph.
  if (hit.kind === "rule") {
    setAskQuery(site, hit.id);
    return;
  }
  const subject: Subject = { id: hit.id, kind: hit.kind as Subject["kind"], title: hit.title, label: hit.label };
  showSubject(site, subject);
}

/**
 * One search over the site's rooms, equipment, findings, cards and rules, ranked in the browser the way the agent's
 * `search` tool ranks them (`lib/search.ts`), over the corpus read from the visitor's copy; recorded answers whose
 * question shares a word come first.
 */
export function SearchResults({ site, query, answers }: { site: string; query: string; answers: readonly RecordedAnswer[] }) {
  const read = usePromise(`search:${site}`, () => searchIndex(site));
  const asked = useMemo(() => answerIndex(answers), [answers]);
  const found = useMemo(() => (read.phase === "ready" ? timedSearch(read.value, query, RESULTS) : null), [read, query]);
  const questions = asked.search(query, null, 2).filter((h) => h.wordsRank !== null);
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
                    {q.title}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {read.phase === "loading" ? (
        <div className="flex flex-col gap-2" role="status" aria-label="Reading the graph to search">
          <Skeleton className="w-3/4" />
          <Skeleton className="w-2/3" />
          <Skeleton className="w-1/2" />
        </div>
      ) : read.phase === "error" ? (
        <p role="alert" className="flex items-start gap-2 type-copy-13 text-text">
          <CircleAlert aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
          {read.error.message}
        </p>
      ) : found && !found.hits.length ? (
        <p className="type-copy-13 text-text-2">Nothing in the graph matches &ldquo;{query}&rdquo;.</p>
      ) : found ? (
        <div className="flex flex-col gap-1">
          <h4 className="type-label-12 text-text-2">In the graph</h4>
          <ul className="flex flex-col">
            {found.hits.map((hit) => (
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
                    {/* Equipment and rooms are known by their tag as much as by their name. */}
                    {(hit.kind === "equipment" || hit.kind === "room") && hit.id !== hit.title ? <span className="truncate type-copy-12 text-text-2">{hit.id}</span> : null}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <p className="type-copy-12 text-text-2 tabular" data-search-ms={found.ms.toFixed(3)}>
            {found.hits.length} of {found.total.toLocaleString("en-GB")} · ranked in {formatMs(found.ms)} in your browser
          </p>
        </div>
      ) : null}
    </section>
  );
}
