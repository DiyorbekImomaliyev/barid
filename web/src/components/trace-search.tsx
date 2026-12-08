import { CircleAlert, MessageSquareText, Search } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { askSearch, setAskQuery, showAnswer, showSubject, type Subject } from "@/components/ask-store";
import { RunPopover, StoreQueryChip } from "@/components/query-chip";
import { Skeleton } from "@/components/ui/states";
import type { RecordedAnswer } from "@/data/fields/ask";
import { kindLabel, searchCopy, useSearch, type Searched } from "@/data/fields/ask-graph";
import type { Read } from "@/data/fields/today";
import { SITE } from "@/data/fields/bundle";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";
import { cn } from "@/lib/cn";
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

// --- The top bar's search: it answers while you type ---------------------------------------------------------------

const BOX_RESULTS = 8;
/** The kinds the box groups its hits by, and each group's title. */
const GROUPS: readonly (readonly [string, string])[] = [
  ["card", "Cards"],
  ["finding", "Findings"],
  ["equipment", "Equipment"],
  ["room", "Rooms"],
  ["rule", "Rules"],
  ["note", "Notes"],
];

/**
 * The hits by kind, each group as Relate ranked it, the groups in the order of their best hit: a room typed by name
 * leads with Rooms, a rule's phrase with Rules.
 */
const grouped = (hits: readonly SearchHit[]) => {
  const best = (kind: string) => {
    const at = hits.findIndex((h) => h.kind === kind);
    return at < 0 ? Number.POSITIVE_INFINITY : at;
  };
  return GROUPS.map(([kind, title]) => ({ kind, title, hits: hits.filter((h) => h.kind === kind) }))
    .filter((g) => g.hits.length)
    .sort((a, b) => best(a.kind) - best(b.kind));
};

/**
 * The top bar's search. Each keystroke runs `agent_search` on the copy of the site on screen (nothing opens before the
 * first one) and lists the best hits by kind. Arrows move, Enter opens the chosen hit or, with none chosen, the results
 * in Ask Barid; Escape closes the list, then clears. The label under the list opens the statement that ranked them.
 */
export function SearchBox() {
  const site = useSite() === "hotel" ? HOTEL_SITE : SITE;
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [shut, setShut] = useState(false);
  const [active, setActive] = useState(-1);
  const list = useId();
  const query = text.trim();
  const key = query ? `${site}|${query}` : "";
  const [state, setState] = useState<{ key: string; read: Read<Searched>; latest: Searched | null }>({ key: "", read: { phase: "loading" }, latest: null });
  useEffect(() => {
    if (!key) return;
    let live = true;
    searchCopy(site, query, BOX_RESULTS).then(
      (value) => {
        if (live) setState({ key, read: { phase: "ready", value }, latest: value });
      },
      (error: unknown) => {
        if (live) setState((s) => ({ key, read: { phase: "error", error: error instanceof Error ? error : new Error(String(error)) }, latest: s.latest }));
      },
    );
    return () => {
      live = false;
    };
  }, [key, site, query]);
  const read: Read<Searched> = state.key === key ? state.read : { phase: "loading" };
  // The last hits stay listed until the next keystroke's arrive.
  const found = read.phase === "ready" ? read.value : state.latest?.site === site ? state.latest : null;
  const groups = found ? grouped(found.hits) : [];
  const flat = groups.flatMap((g) => g.hits);
  const shown = query.length > 0 && !shut;
  const box = useRef<HTMLDivElement>(null);
  // A press outside the box and outside the statement it opened closes the list.
  useEffect(() => {
    if (!shown) return;
    const onDown = (e: PointerEvent) => {
      const target = e.target as Element | null;
      if (box.current?.contains(target) || target?.closest('[role="dialog"]')) return;
      setShut(true);
    };
    document.addEventListener("pointerdown", onDown);
    return () => {
      document.removeEventListener("pointerdown", onDown);
    };
  }, [shown]);
  const choose = (hit: SearchHit | null) => {
    setText("");
    setActive(-1);
    document.getElementById("global-search")?.blur();
    if (hit === null) askSearch(query);
    else if (hit.kind === "card") void navigate(`/findings/${encodeURIComponent(hit.id)}/review${site === HOTEL_SITE ? "?site=hotel" : ""}`);
    else open(site, hit);
  };
  let n = -1;
  return (
    <div ref={box} className="relative max-tablet:hidden">
      <label className="flex h-(--control) w-80 items-center gap-2 rounded-(--radius-md) border border-border bg-surface px-2.5 text-text-3 focus-within:border-border-strong max-desktop:w-56">
        <Search aria-hidden className="size-(--icon)" />
        <input
          id="global-search"
          type="search"
          role="combobox"
          autoComplete="off"
          aria-expanded={shown}
          aria-controls={list}
          aria-autocomplete="list"
          aria-activedescendant={shown && active >= 0 ? `${list}-${String(active)}` : undefined}
          placeholder="Search rooms, equipment, findings"
          aria-label="Search rooms, equipment, findings"
          value={text}
          onChange={(e) => {
            setText(e.currentTarget.value);
            setShut(false);
            setActive(-1);
          }}
          onFocus={() => {
            setShut(false);
          }}
          onBlur={(e) => {
            // Focus that moves into the box or into the statement it opened keeps the list.
            const to = e.relatedTarget;
            if (!box.current?.contains(to) && !to?.closest('[role="dialog"]')) setShut(true);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              setShut(false);
              if (flat.length) setActive(e.key === "ArrowDown" ? (active + 1) % flat.length : (active - 1 + flat.length) % flat.length);
            } else if (e.key === "Enter" && query) {
              e.preventDefault();
              choose(shown ? (flat[active] ?? null) : null);
            } else if (e.key === "Escape") {
              e.preventDefault();
              if (shown) setShut(true);
              else {
                setText("");
                e.currentTarget.blur();
              }
            }
          }}
          className="min-w-0 flex-1 bg-transparent type-copy-13 text-text outline-none placeholder:text-text-3"
        />
        <kbd className="rounded-(--radius-sm) border border-border px-1.5 type-mono-12 text-text-3">/</kbd>
      </label>
      {shown ? (
        // The input keeps focus throughout: a press in the list would blur it first, so presses do not take focus.
        <div
          role="presentation"
          onMouseDown={(e) => {
            e.preventDefault();
          }}
          className="absolute top-full left-0 z-(--z-popover) mt-1 flex w-(--popover-w) max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-(--radius-md) border border-border bg-raised shadow-e2"
        >
          <ul id={list} role="listbox" aria-label="Search results" aria-busy={read.phase === "loading"} className="flex max-h-(--popover-max-h) flex-col gap-2 overflow-y-auto p-2">
            {read.phase === "error" ? (
              <li role="presentation" className="flex items-start gap-2 p-2 type-copy-13 text-text">
                <CircleAlert aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
                {read.error.message}
              </li>
            ) : !found ? (
              <li role="presentation" className="flex flex-col gap-2 p-2">
                <Skeleton className="w-3/4" />
                <Skeleton className="w-1/2" />
              </li>
            ) : !flat.length ? (
              <li role="presentation" className="p-2 type-copy-13 text-text-2">
                No match for &ldquo;{query}&rdquo;
              </li>
            ) : (
              groups.map((g) => (
                <li key={g.kind} role="presentation" className="flex flex-col">
                  <span aria-hidden className="px-2 pb-1 type-label-12 text-text-3">
                    {g.title}
                  </span>
                  <ul role="group" aria-label={g.title} className="flex flex-col">
                    {g.hits.map((hit) => {
                      n += 1;
                      const at = n;
                      return (
                        <li
                          key={hit.id}
                          id={`${list}-${String(at)}`}
                          role="option"
                          aria-selected={at === active}
                          data-hit={hit.id}
                          onMouseEnter={() => {
                            setActive(at);
                          }}
                          onClick={() => {
                            choose(hit);
                          }}
                          className={cn("flex cursor-default flex-col rounded-(--radius-sm) px-2 py-1.5", at === active && "bg-hover")}
                        >
                          <span className="truncate type-copy-13 text-text">{hit.title}</span>
                          <span className="truncate type-copy-12 text-text-2">{[kindOf(hit), placeOf(hit)].filter(Boolean).join(" · ")}</span>
                        </li>
                      );
                    })}
                  </ul>
                </li>
              ))
            )}
          </ul>
          {found ? (
            <div className="flex items-center justify-between gap-3 border-t border-border-subtle px-3 py-2 type-copy-12 text-text-2">
              <RunPopover
                run={found.run}
                params={found.params}
                label="Search"
                trigger={
                  <button
                    type="button"
                    tabIndex={-1}
                    data-box-search-ms={found.run.ms.toFixed(3)}
                    className="rounded-(--radius-sm) tabular underline decoration-border-strong decoration-dotted underline-offset-2 hover:text-text"
                  >
                    Full-text and vector, ranked in Relate · {formatMs(found.run.ms)}
                  </button>
                }
              />
              <span className="text-text-3">Enter: all in Ask Barid</span>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
