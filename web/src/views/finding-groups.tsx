import { History } from "lucide-react";
import { Link } from "react-router";

import { StoreMoney } from "@/components/finding-card";
import { StoreQueryChip } from "@/components/query-chip";
import { StatusIcon } from "@/components/status";
import { Disclosure } from "@/components/ui/popover";
import type { CardEvidence } from "@/data/contract";
import { isActive, splitAt, type Episode } from "@/data/episodes";
import { useJudgment, type ExploreFinding, type ExploreState } from "@/data/explore";
import { figureOf } from "@/data/fields/today";
import { useNow } from "@/data/time";
import { dayYear, int } from "@/lib/format";
import { shownWorkOrder } from "@/data/contract";

/** A place's findings at the app time: what is running first, then the ones that ended, collapsed. */

const FACT_LABEL: Readonly<Record<CardEvidence["fact"], string>> = { finding: "The finding", reason: "The reasoning", value: "The figure" };
const date = (t: number) => dayYear(new Date(t));

/** A card's figure on one line: kWh and its basis lead, money small. */
function RowFigure({ finding }: { finding: ExploreFinding }) {
  const f = figureOf(finding.item.card.value);
  if (f.kind === "none") return <span className="type-copy-12 text-text-2">No saving estimated</span>;
  return (
    <span className="flex flex-wrap items-baseline gap-x-1.5 type-copy-12 text-text-2">
      <span className="type-label-13 tabular text-text">{int(f.kwh)}</span>
      <span>
        kWh{f.frame ? ` ${f.frame}` : ""} · {f.basis}
        {f.simulated ? ", simulated" : ""}
      </span>
      <StoreMoney kwh={f.kwh} qar={f.qar} className="text-text-3" />
    </span>
  );
}

/** The selected card's record in the store: the judgment that explains it, its work order and the queries behind it. */
function FindingRecord({ finding }: { finding: ExploreFinding }) {
  const { card, place } = finding.item;
  const judgment = useJudgment(card.judgment);
  const trace = judgment.phase === "ready" ? judgment.value : null;
  const order = place?.workOrder ?? { id: card.work_order, status: null };
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 type-copy-12">
      <dt className="text-text-2">Judgment</dt>
      <dd className="min-w-0 text-text">
        {!card.judgment ? (
          <span className="text-text-2">None yet</span>
        ) : judgment.phase === "loading" ? (
          <span className="text-text-2">Reading…</span>
        ) : judgment.phase === "error" ? (
          <span className="text-text-2">{judgment.error.message}</span>
        ) : trace ? (
          <>
            {/* `data-agent-text`: the judgment's claim, quoted as the store holds it. */}
            <span data-agent-text="" className="line-clamp-3 text-pretty">
              {trace.claim}
            </span>
            <span className="block text-text-2 tabular" title={trace.id}>
              {trace.confidence ? `${String(Math.round(trace.confidence * 100))}% sure` : trace.id}
            </span>
          </>
        ) : (
          <span className="text-text-2">Not in your copy</span>
        )}
      </dd>
      <dt className="text-text-2">Work order</dt>
      <dd className="min-w-0 text-text">
        <span className="type-mono-12">{shownWorkOrder(order.id)}</span>
        <span className="text-text-2"> · {order.status ?? "opens when approved"}</span>
      </dd>
      <dt className="text-text-2">Evidence</dt>
      <dd className="flex min-w-0 flex-wrap gap-1.5">
        {card.evidence.map((e) => (
          <StoreQueryChip key={`${e.fact}:${e.query}`} query={e.query} params={e.params} label={FACT_LABEL[e.fact]} />
        ))}
      </dd>
    </dl>
  );
}

/** What the full rule says and the ids behind the row, on demand. */
function RuleAndIds({ cs, episode }: { cs: ExploreState; episode: Episode }) {
  const rule = cs.data.rules.find((r) => r.id === episode.rule);
  return (
    <Disclosure summary="Rule and ids" buttonClassName="type-label-12">
      <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 type-copy-12">
        <dt className="text-text-2">Rule</dt>
        <dd className="min-w-0 text-text">{rule?.title ?? episode.rule}</dd>
        <dt className="text-text-2">Finding</dt>
        <dd className="type-mono-12 min-w-0 break-all text-text">{episode.fault.id}</dd>
        {episode.card ? (
          <>
            <dt className="text-text-2">Card</dt>
            <dd className="type-mono-12 min-w-0 break-all text-text">{episode.card.id}</dd>
          </>
        ) : null}
      </dl>
    </Disclosure>
  );
}

function when(e: Episode, t: number): string {
  if (isActive(e, t)) return `Since ${date(e.from)}`;
  return e.to !== null && e.to <= t ? `Ended ${date(e.lastSeen)}` : `Starts ${date(e.from)}`;
}

function Row({
  cs,
  episode,
  selected,
  onSelect,
  t,
  latest,
}: {
  cs: ExploreState;
  episode: Episode;
  selected: boolean;
  onSelect: (id: string) => void;
  t: number;
  latest: boolean;
}) {
  const running = isActive(episode, t);
  const line = (
    <>
      {running ? (
        <StatusIcon status={episode.status} className="mt-0.5" />
      ) : (
        <History role="img" aria-label="Ended" className="mt-0.5 size-(--icon) shrink-0 text-text-3" />
      )}
      <span className="flex min-w-0 flex-1 flex-col gap-1">
        <span id={`f-${episode.id}`} className="type-label-13 text-balance text-text">
          {episode.title}
        </span>
        <span className="type-copy-12 text-text-2 tabular">{when(episode, t)}</span>
        {latest && running && episode.card ? <RowFigure finding={episode.card} /> : null}
      </span>
    </>
  );
  if (!selected)
    return (
      <button
        type="button"
        onClick={() => {
          onSelect(episode.id);
        }}
        className="flex w-full items-start gap-2.5 rounded-(--radius-md) border border-border-subtle bg-surface px-3 py-2.5 text-left hover:border-border-strong"
      >
        {line}
      </button>
    );
  return (
    <article
      data-card={episode.id}
      aria-labelledby={`f-${episode.id}`}
      aria-current="true"
      className="relative flex flex-col gap-2.5 rounded-(--radius-md) border border-border-strong bg-surface px-3 py-2.5"
    >
      <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-(--radius-full) bg-accent" />
      <div className="flex items-start gap-2.5">{line}</div>
      <div className="flex flex-col gap-2 pl-6.5">
        {episode.card ? <FindingRecord finding={episode.card} /> : null}
        <RuleAndIds cs={cs} episode={episode} />
      </div>
      {episode.card ? (
        <div className="flex items-center justify-end">
          <Link
            to={`/findings/${encodeURIComponent(episode.card.id)}/review`}
            className="inline-flex h-(--control-sm) items-center rounded-(--radius-md) bg-accent-solid px-3 type-label-13 text-on-solid hover:bg-accent-solid-hover"
          >
            Review
          </Link>
        </div>
      ) : null}
    </article>
  );
}

/**
 * The findings of one place: running at the selected time first, each with since when; then "Earlier" with its count,
 * collapsed (open when the selected finding is in it), each with the day it ended. One finding is one row.
 */
export function FindingGroups({
  cs,
  episodes,
  selected,
  onSelect,
}: {
  cs: ExploreState;
  episodes: readonly Episode[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  // The amounts stand on the latest data, so a replay leaves them out rather than show them at the wrong hour.
  const { t: at, latest } = useNow(cs.data);
  const t = at.getTime();
  if (cs.inbox.phase === "loading") return <p className="type-copy-13 text-text-2">Reading your copy…</p>;
  if (cs.inbox.phase === "error") return <p className="type-copy-13 text-text-2">{cs.inbox.error.message}</p>;
  const { running, earlier } = splitAt(episodes, t);
  // A finding picked while the time stands before it began is still shown, so the selection is never lost.
  const pinned = episodes.find((e) => e.id === selected && !running.includes(e) && !earlier.includes(e));
  const row = (e: Episode) => <Row key={e.id} cs={cs} episode={e} selected={e.id === selected} onSelect={onSelect} t={t} latest={latest} />;
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-2">
        {pinned ? row(pinned) : null}
        {running.length ? running.map(row) : pinned ? null : <p className="type-copy-13 text-text-2">No open finding</p>}
      </div>
      {earlier.length ? (
        <Disclosure summary={`Earlier · ${String(earlier.length)}`} defaultOpen={earlier.some((e) => e.id === selected)}>
          <div className="mt-2 flex flex-col gap-2">{earlier.map(row)}</div>
        </Disclosure>
      ) : null}
    </div>
  );
}
