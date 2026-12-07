import { ArrowLeft, Bot, CircleAlert, Search } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { setAskQuery, showAnswer, showHome, useAskState, type Subject } from "@/components/ask-store";
import { FaultMark, Standing, StoreFigure } from "@/components/finding-card";
import { WhatsAffected } from "@/components/trace-affected";
import { DaysLikeThis } from "@/components/trace-days";
import { SearchResults } from "@/components/trace-search";
import { Evidence, ExploreTrail, ShowYourWork, UsageLine } from "@/components/trace-steps";
import { Disclosure } from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/states";
import { Tooltip } from "@/components/ui/tooltip";
import { leadOf, modelName, storeName, useAnswers, type RecordedAnswer } from "@/data/fields/ask";
import { kindLabel, useAffected, useSimilarDays, type AffectedRead } from "@/data/fields/ask-graph";
import { SITE } from "@/data/fields/bundle";
import { figureOf, isRunning, useInbox, type TodayItem } from "@/data/fields/today";
import type { ExploreFinding } from "@/data/explore";
import type { Names } from "@/data/names";
import { dayYear, isoDay } from "@/lib/format";
import { plain } from "@/lib/plain-text";

/**
 * Ask Barid on real data, with no model in the browser: the questions the agent was asked and answered on the campus
 * store, replayed as recorded with every call it made; one search over the site's graph; and, for any card, unit or
 * room, what it serves and feeds and the days shaped like its day, read on the visitor's copy.
 */

const reviewHref = (card: string) => `/findings/${encodeURIComponent(card)}/review`;

/** The cards on the copy that an answer's findings explain, in the order of the findings. */
function cardsFor(answer: RecordedAnswer, items: readonly TodayItem[]): TodayItem[] {
  const byJudgment = new Map<string, TodayItem[]>();
  for (const item of items) {
    const j = item.card.judgment;
    if (j) byJudgment.set(j, [...(byJudgment.get(j) ?? []), item]);
  }
  const seen = new Set<string>();
  return answer.findings.flatMap((f) => (f.judgment ? (byJudgment.get(f.judgment) ?? []) : [])).filter((i) => !seen.has(i.card.id) && Boolean(seen.add(i.card.id)));
}

function Back({ children }: { children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={showHome}
      className="-ml-1 inline-flex h-7 items-center gap-1 self-start rounded-(--radius-sm) px-1 type-label-13 text-text-2 hover:bg-hover hover:text-text"
    >
      <ArrowLeft aria-hidden className="size-(--icon-sm)" />
      {children}
    </button>
  );
}

/** A card as the answer shows it: its mark, title and standing, its one figure and Review. */
function AnswerCard({ item }: { item: TodayItem }) {
  const { card } = item;
  const running = isRunning(card);
  return (
    <article aria-label={card.title} data-card={card.id} className="flex flex-col gap-2 rounded-(--radius-md) border border-border bg-surface px-3 pt-2.5 pb-3">
      <div className="flex items-start gap-2">
        <FaultMark card={card} className="mt-0.5" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h4 className="type-label-14 text-balance text-text">{card.title}</h4>
          <Standing card={card} />
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pl-6.5">
        <StoreFigure figure={figureOf(card.value, running)} />
        <span className="flex-1" />
        <Link
          to={reviewHref(card.id)}
          className="inline-flex h-(--control-sm) items-center rounded-(--radius-md) bg-accent-solid px-3 type-label-13 text-on-solid hover:bg-accent-solid-hover"
        >
          Review
        </Link>
      </div>
    </article>
  );
}

function AnswerView({ answer, site }: { answer: RecordedAnswer; site: string }) {
  const { inbox } = useInbox(site);
  const cards = inbox.phase === "ready" ? cardsFor(answer, inbox.value.items) : [];
  const recorded = dayYear(answer.recordedAt);
  return (
    <article aria-label="Recorded answer" className="flex flex-col gap-4" data-answer={answer.id}>
      <Back>Questions</Back>
      <p data-agent-text="" data-asked="" className="ml-auto max-w-(--bubble-max) rounded-(--radius-md) bg-raised px-3 py-2 type-copy-14 text-pretty wrap-break-word text-text">
        {answer.question}
      </p>
      <div className="flex flex-col gap-3">
        <div className="flex flex-col gap-1" data-recorded="">
          <span className="flex items-center gap-2 type-label-12 text-text-2">
            <span className="inline-flex size-5 items-center justify-center rounded-(--radius-full) bg-accent-subtle text-accent">
              <Bot aria-hidden className="size-(--icon-sm)" />
            </span>
            Barid · recorded answer
          </span>
          <span className="type-copy-12 text-text-2">
            {recorded} · {modelName(answer.model)} · on{" "}
            <Tooltip label={answer.store}>
              <span tabIndex={0} className="underline decoration-dotted underline-offset-2">
                {storeName(answer.store)}
              </span>
            </Tooltip>
            {answer.asOf ? `, data to ${dayYear(isoDay(answer.asOf))}` : ""}
          </span>
        </div>
        <p data-agent-text="" className="type-label-14 text-pretty text-text" data-lead="">
          {plain(leadOf(answer))}
        </p>
        {inbox.phase === "loading" ? <Skeleton className="h-20 w-full" /> : cards[0] ? <AnswerCard item={cards[0]} /> : null}
        <FullAnswer answer={answer} cards={cards} />
        <ExploreTrail answer={answer} />
        <Evidence answer={answer} />
        <ShowYourWork answer={answer} site={site} />
        <UsageLine answer={answer} />
      </div>
    </article>
  );
}

function FullAnswer({ answer, cards }: { answer: RecordedAnswer; cards: readonly TodayItem[] }) {
  const titles = new Map(cards.map((i) => [i.card.judgment, i]));
  return (
    <Disclosure summary="Full answer" buttonClassName="type-label-13 text-text-2">
      <div className="mt-2 flex flex-col gap-3" data-agent-text="">
        {answer.summary.split(/\n{2,}/).map((p) => (
          <p key={p.slice(0, 40)} className="type-copy-13 text-pretty text-text">
            {plain(p)}
          </p>
        ))}
        <ol className="flex flex-col gap-3">
          {answer.findings.map((f, i) => {
            const item = f.judgment ? titles.get(f.judgment) : undefined;
            return (
              <li key={f.judgment ?? i} className="flex flex-col gap-1 border-l border-border pl-3">
                {item ? (
                  <Link to={reviewHref(item.card.id)} className="type-label-13 text-accent hover:underline">
                    {item.card.title}
                  </Link>
                ) : null}
                <p className="type-copy-13 text-pretty text-text">{plain(f.claim)}</p>
                {f.action ? <p className="type-copy-12 text-pretty text-text-2">{plain(f.action)}</p> : null}
              </li>
            );
          })}
        </ol>
        {answer.openQuestions.length ? (
          <div className="flex flex-col gap-1">
            <h5 className="type-label-12 text-text-2">Open questions</h5>
            <ul className="flex list-disc flex-col gap-1 pl-4">
              {answer.openQuestions.map((q) => (
                <li key={q} className="type-copy-12 text-text-2">
                  {plain(q)}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    </Disclosure>
  );
}

const UNIT_LABELS = new Set(["CoolingPlant", "ETS", "AHU", "FCU", "Room"]);

/** Connections on the campus, opened on the card's path or on the unit nearest the node. */
function connectionsHref(site: string, subject: Subject, read: AffectedRead | null): string | null {
  if (site !== SITE) return null;
  if (subject.kind === "card") return `/explore?view=connections&finding=${encodeURIComponent(subject.id)}`;
  if (!read) return null;
  const start = read.affected.start;
  const unit = start && UNIT_LABELS.has(start.label) ? start : read.affected.upstream.flatMap((r) => r.names.concat()).find((n) => UNIT_LABELS.has(n.label));
  return unit ? `/explore?view=connections&node=${encodeURIComponent(unit.id)}` : null;
}

/** What's affected and Days like this, for a node; a card reads them from its finding and its last day. */
function GraphAround({ site, subject, from, day }: { site: string; subject: Subject; from: string | null; day: string | null }) {
  const affected = useAffected(site, from);
  const days = useSimilarDays(site, affected.phase === "ready" ? affected.value.rows : null, day);
  return (
    <>
      <WhatsAffected read={affected} connections={connectionsHref(site, subject, affected.phase === "ready" ? affected.value : null)} />
      <DaysLikeThis read={affected.phase === "error" ? affected : days} />
    </>
  );
}

function SubjectView({ site, subject, back = true }: { site: string; subject: Subject; back?: boolean }) {
  const { inbox } = useInbox(site);
  const item = subject.kind === "card" && inbox.phase === "ready" ? inbox.value.items.find((i) => i.card.id === subject.id) : undefined;
  const from = subject.kind === "card" ? (item?.card.finding.id ?? null) : subject.id;
  const day = item?.card.finding.last_seen?.slice(0, 10) ?? null;
  return (
    <article aria-label={subject.title} className="flex flex-col gap-4" data-subject={subject.id}>
      {back ? <Back>Back</Back> : null}
      {item ? (
        <AnswerCard item={item} />
      ) : (
        <header className="flex flex-col gap-0.5">
          <h3 className="type-heading-16 text-balance text-text">{subject.title}</h3>
          <Tooltip label={subject.id}>
            <span tabIndex={0} className="self-start type-copy-12 text-text-2">
              {kindLabel(subject.kind, subject.label)}
            </span>
          </Tooltip>
        </header>
      )}
      {subject.kind === "card" && inbox.phase === "loading" ? <Skeleton className="w-2/3" /> : <GraphAround site={site} subject={subject} from={from} day={day} />}
    </article>
  );
}

/** The card in view (on Review, or selected on Explore), as a subject of its own. */
function InView({ site, card }: { site: string; card: string }) {
  const { inbox } = useInbox(site);
  const item = inbox.phase === "ready" ? inbox.value.items.find((i) => i.card.id === card) : undefined;
  if (inbox.phase === "loading") return <Skeleton className="h-20 w-full" />;
  if (!item) return null;
  return <SubjectView site={site} back={false} subject={{ id: card, kind: "card", title: item.card.title, label: "InboxItem" }} />;
}

/** Example searches, so the graph answers before anyone types. */
const TRY: Readonly<Record<string, readonly string[]>> = {
  [SITE]: ["Lecture Hall air unit", "too cold", "library second floor"],
  "qa-doh-hotel": ["pool", "east riser", "humidity"],
};

function Home({ site, card, answers }: { site: string; card: string | null; answers: ReturnType<typeof useAnswers> }) {
  const recorded = answers.phase === "ready" ? answers.value : [];
  return (
    <div className="flex min-h-full flex-col gap-6">
      {card ? <InView site={site} card={card} /> : null}
      <section aria-labelledby="ask-recorded" className="mt-auto flex flex-col gap-3">
        <h3 id="ask-recorded" className="type-copy-13 text-text-2">
          {answers.phase === "loading" ? "Reading the recorded answers…" : "Recorded answers"}
        </h3>
        {answers.phase === "error" ? (
          <p role="alert" className="flex items-start gap-2 type-copy-13 text-text">
            <CircleAlert aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
            {answers.error.message}
          </p>
        ) : answers.phase === "ready" && !recorded.length ? (
          <p className="type-copy-13 text-text" data-no-answers="">
            No answers are recorded for {site === SITE ? "this site" : "the hotel"} yet.
          </p>
        ) : (
          <div className="flex flex-col items-start gap-2">
            {recorded.map((a) => (
              <button
                key={a.id}
                type="button"
                data-question={a.id}
                onClick={() => {
                  showAnswer(site, a.id);
                }}
                className="rounded-(--radius-md) border border-border px-3 py-1.5 text-left type-copy-13 text-text hover:border-border-strong hover:bg-hover"
              >
                {/* `data-agent-text`: the question as it was asked, quoted; in full. */}
                <span data-agent-text="" className="text-pretty wrap-break-word">
                  {a.question}
                </span>
              </button>
            ))}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="type-copy-12 text-text-2">Try</span>
          {(TRY[site] ?? []).map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => {
                setAskQuery(site, q);
              }}
              className="inline-flex h-6 items-center rounded-(--radius-sm) bg-overlay px-2 type-label-12 text-text hover:bg-hover"
            >
              {q}
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}

/** The search box where a composer would be: it searches the graph and the recorded questions. */
function AskSearch({ site, query }: { site: string; query: string }) {
  return (
    <div className="shrink-0 border-t border-border-subtle p-3">
      <label className="flex h-(--control) items-center gap-2 rounded-(--radius-md) border border-border-strong bg-surface px-2.5 text-text-2 focus-within:border-accent">
        <Search aria-hidden className="size-(--icon)" />
        <input
          type="search"
          value={query}
          onChange={(e) => {
            setAskQuery(site, e.target.value);
          }}
          placeholder="Search rooms, equipment, findings, rules"
          aria-label="Search rooms, equipment, findings and rules"
          data-ask-search=""
          className="min-w-0 flex-1 bg-transparent type-copy-14 text-text outline-none placeholder:text-text-3"
        />
      </label>
    </div>
  );
}

/** The panel: what it shows follows the shared state; the site's answers load when it first opens. */
export function AskPanel({ site, card }: { site: string; card: string | null }) {
  const { query, view } = useAskState(site);
  const answers = useAnswers(site);
  const recorded = answers.phase === "ready" ? answers.value : [];
  const answer = view.kind === "answer" ? recorded.find((a) => a.id === view.id) : undefined;
  let body: ReactNode;
  if (view.kind === "answer" && answers.phase === "loading") body = <Skeleton className="h-24 w-full" />;
  else if (answer) body = <AnswerView answer={answer} site={site} />;
  else if (view.kind === "subject") body = <SubjectView site={site} subject={view.subject} />;
  else if (query.trim()) body = <SearchResults site={site} query={query} answers={recorded} />;
  else body = <Home site={site} card={card} answers={answers} />;
  return (
    <div className="flex h-full min-h-0 flex-col" data-site={site}>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4" tabIndex={0} aria-label="Questions" data-ask-body="">
        {body}
      </div>
      <AskSearch site={site} query={query} />
    </div>
  );
}

/** Explore's "Ask Barid" tab: the same panel, with the card Explore has selected in view. */
export function StoreQuestions({ finding }: { finding: ExploreFinding | null; names: Names }) {
  return <AskPanel site={SITE} card={finding?.item.card.id ?? null} />;
}
