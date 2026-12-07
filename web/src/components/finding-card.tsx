import { History, ShieldCheck } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import { Link } from "react-router";

import { StatusIcon } from "@/components/status";
import { Disclosure, InfoMark } from "@/components/ui/popover";
import { Tooltip } from "@/components/ui/tooltip";
import type { InboxCard } from "@/data/contract";
import {
  approvalChange,
  changeLines,
  effectLines,
  figureOf,
  isRunning,
  placeParts,
  standingOf,
  statusOf,
  type Figure,
  type TodayItem,
} from "@/data/fields/today";
import { PEG, roleOf, usePrices, useRole, useSite } from "@/data/prefs";
import { cn } from "@/lib/cn";
import { dollars, int, rough, roughly } from "@/lib/format";

// ---------------------------------------------------------------- the store's cards (Today and Review)

/**
 * Money for a store figure, in the viewer's currency: the store's price, or the viewer's own rate when set. A rough
 * figure's money is priced from the kWh it shows (`shown`) and is as rough: two significant figures.
 */
export function StoreMoney({ kwh, qar, shown, className }: { kwh: number; qar: number | null; shown?: number; className?: string }) {
  const { currency, tariff } = usePrices();
  const base = shown ?? kwh;
  const amount = tariff !== null ? base * tariff : qar === null || !kwh ? qar : (qar * base) / kwh;
  // Nothing to price says nothing: a zero estimate shows its kWh alone.
  if (!amount) return null;
  const say = (v: number) => (shown === undefined ? v : roughly(v));
  return (
    <span className={cn("tabular whitespace-nowrap", className)}>
      {currency === "USD" ? `$${dollars(say(amount / PEG) * PEG)}` : `QAR\u00a0${int(say(amount))}`}
    </span>
  );
}

/** Where the estimates' method and its limits are written down. */
const ESTIMATE_CARD = "docs/model-cards/fault-cost-estimate.md";

/** What the store's figure rests on: its period, its range, its note, simulated or not. */
function StoreFigureDetail({ figure }: { figure: Figure }) {
  if (figure.kind === "none") return <p className="type-copy-13 text-text">{figure.note ?? "Barid has no way to estimate a saving for this finding."}</p>;
  return (
    <>
      <p className="type-copy-13 text-text">
        {int(figure.kwh)}&nbsp;kWh of electricity at the cooling plant, {figure.basis === "measured" ? "measured" : "a rough estimate"}
        {figure.period ? `, ${figure.period}` : ""}.
        {figure.low !== null && figure.high !== null ? ` Range ${int(figure.low)} to ${int(figure.high)}\u00a0kWh.` : ""}
      </p>
      {figure.note ? <p className="type-copy-13 text-text">{figure.note}</p> : null}
      {figure.basis === "measured" ? null : (
        <p className="type-copy-12 text-text-2" data-estimate-card="">
          A screening estimate, not a measurement. How rough it is: <span className="type-mono-12 break-all text-text">{ESTIMATE_CARD}</span>
        </p>
      )}
      <p className="type-copy-12 text-text-2">
        {figure.simulated ? "Simulated: the campus is Barid's twin, not a real building. " : ""}
        <Link to="/settings#prices" className="text-text underline decoration-dotted underline-offset-2">
          Money at your rate
        </Link>
      </p>
    </>
  );
}

/**
 * One figure: electricity in kWh leads, its period and basis follow, money once and small. With the card's id it is
 * tagged for the browser's facts check, so the same card's figure must read the same on Today and on Review.
 */
export function StoreFigure({ figure, size = "md", chip, card }: { figure: Figure; size?: "md" | "lg"; chip?: ReactNode; card?: string }) {
  const key = card && figure.kind !== "none" ? `card.${card}.kwh` : undefined;
  // An estimate reads at two significant figures, as rough as it is; a measured saving reads in full.
  const measured = figure.kind !== "none" && figure.basis === "measured";
  return (
    <span
      className="flex flex-wrap items-baseline gap-x-1.5 gap-y-1"
      data-headline={key ? card : undefined}
      data-headline-fact={key}
      data-headline-kwh={key && figure.kind !== "none" ? String(figure.kwh) : undefined}
      data-headline-qar={key && figure.kind !== "none" && figure.qar !== null ? String(figure.qar) : undefined}
    >
      {figure.kind === "none" ? (
        <span className="type-label-14 text-text-2">No saving estimated</span>
      ) : (
        <>
          <span className={cn(size === "lg" ? "type-heading-24" : "type-heading-20", "text-text tabular")} data-fact={key}>
            {measured ? int(figure.kwh) : rough(figure.kwh)}
          </span>{" "}
          <span className="type-copy-13 text-text-2" data-basis={figure.basis}>
            kWh{figure.frame ? " " : ""}
            {figure.frame ? <span data-headline-frame="">{figure.frame}</span> : null} · {measured ? "measured" : "rough estimate"}
            {figure.simulated ? ", simulated" : ""}
          </span>
          {/* A measured saving keeps its range on the line; an estimate's is in its detail, one click away. */}
          {measured && figure.low !== null && figure.high !== null ? (
            <span className="type-copy-12 text-text-3 tabular">
              range {int(figure.low)} to {int(figure.high)}
            </span>
          ) : null}
          <StoreMoney kwh={figure.kwh} qar={figure.qar} {...(measured ? {} : { shown: roughly(figure.kwh) })} className="type-copy-12 text-text-3" />
        </>
      )}
      <InfoMark label="About this figure" keep className="self-center">
        <StoreFigureDetail figure={figure} />
      </InfoMark>
      {chip}
    </span>
  );
}

/**
 * Building · floors · unit, each a way into Explore; the ids are in the tooltips. `short` says the building and floors
 * only, where the title and the path already name the unit.
 */
export function StorePlace({ item, className, short = false }: { item: TodayItem; className?: string; short?: boolean }) {
  const { card, place } = item;
  const floor = place?.floors[0]?.id ?? "none";
  // The address names its site, so a link pasted elsewhere opens on the same site.
  const site = useSite();
  const to = `/explore?finding=${encodeURIComponent(card.id)}&floor=${floor}${place?.building ? `&building=${place.building.id}` : ""}&site=${site}`;
  return (
    <nav aria-label={`Where: ${card.title}`} className={cn("flex min-w-0 flex-wrap items-center gap-x-1.5 type-copy-13 text-text-2", className)}>
      {placeParts(item)
        .slice(0, short ? 2 : undefined)
        .map((p, i) => (
          <Fragment key={p.ids}>
            {i > 0 ? (
              <span aria-hidden className="text-text-3">
                ·
              </span>
            ) : null}
            <Tooltip label={p.ids}>
              <Link to={to} className="rounded-(--radius-sm) hover:text-accent hover:underline">
                {p.label}
              </Link>
            </Tooltip>
          </Fragment>
        ))}
    </nav>
  );
}

/** The card's mark: the status icon while its fault runs; a quiet, decorative one once it has ended. */
export function FaultMark({ card, size = "md", className }: { card: InboxCard; size?: "md" | "lg"; className?: string }) {
  if (isRunning(card)) return <StatusIcon status={statusOf(card)} size={size} {...(className ? { className } : {})} />;
  return <History aria-hidden className={cn(size === "lg" ? "size-(--icon-lg)" : "size-(--icon)", "shrink-0 text-text-3", className)} />;
}

/** Where the fault stands: "Running since 3 Oct 2026" or "Ended 8 Feb 2026"; a safety-floor finding keeps its mark. */
export function Standing({ card, className }: { card: InboxCard; className?: string }) {
  const { running, text } = standingOf(card);
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap type-copy-13 tabular", running ? "text-text" : "text-text-3", className)}>
      {text}
      {card.finding.safety_floor ? (
        <Tooltip label="Safety floor: this rule guards comfort or health. A note can lower the card but never keep it quiet.">
          <span tabIndex={0} className="inline-flex items-center gap-1 rounded-(--radius-sm) text-text-2">
            <ShieldCheck aria-hidden className="size-(--icon-sm)" />
            Safety floor
          </span>
        </Tooltip>
      ) : null}
    </span>
  );
}

/** The graph change approving makes, as the preview prints it. */
export function GraphChangeBlock({ item }: { item: TodayItem }) {
  const role = useRole();
  const lines = approvalChange(item, roleOf(role).name.toLowerCase()).flatMap(changeLines);
  return (
    <pre className="mt-1.5 overflow-x-auto rounded-(--radius-md) bg-bg p-3 type-mono-12 text-text-2" aria-label="The graph change approving makes">
      {lines.join("\n")}
    </pre>
  );
}

/**
 * Today's card from the store: title, place, one figure, the store's two plain lines on what approving does, and the
 * graph change behind a disclosure.
 */
export function StoreCard({
  item,
  selected,
  onHover,
  actions,
  tour,
  place,
  memory,
  children,
  brief = false,
}: {
  item: TodayItem;
  selected?: boolean;
  onHover?: (hovering: boolean) => void;
  actions?: ReactNode;
  tour?: string | undefined;
  /** Instead of the building, floors and unit: where the card is, when the screen says it in its own words. */
  place?: ReactNode;
  /** What the product remembers about the card (`MemoryPanel`); it draws nothing when there is none. */
  memory?: ReactNode;
  /** Under the title and place, above the figure: what the screen adds to the card. */
  children?: ReactNode;
  /** The card as a list shows it: title, place, figure and actions; what approving does stays on Review. */
  brief?: boolean;
}) {
  const { card } = item;
  const { running } = standingOf(card);
  const id = `card-${String(card.rank)}`;
  return (
    <article
      data-tour={tour}
      data-card={card.id}
      data-running={running}
      aria-labelledby={id}
      aria-current={selected ? "true" : undefined}
      onMouseEnter={onHover ? () => onHover(true) : undefined}
      onMouseLeave={onHover ? () => onHover(false) : undefined}
      className={cn(
        "relative flex flex-col gap-2.5 rounded-(--radius-md) border bg-surface px-4 pt-3.5 pb-3",
        selected ? "border-border-strong" : running ? "border-border" : "border-border-subtle",
      )}
    >
      {selected ? <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-(--radius-full) bg-accent" /> : null}
      <header className="flex items-start gap-2.5">
        <FaultMark card={card} className="mt-0.5" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h3 id={id} className={cn("type-heading-16 text-balance", running ? "text-text" : "text-text-2")}>
            {card.title}
          </h3>
          <div className="flex min-w-0 flex-wrap items-center gap-x-1.5">
            {place ?? <StorePlace item={item} short={brief} />}
            <span aria-hidden className="text-text-3">
              ·
            </span>
            <Standing card={card} />
          </div>
        </div>
      </header>
      {children}
      {memory ? <div className="pl-6.5 empty:hidden">{memory}</div> : null}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pl-6.5">
        <StoreFigure figure={figureOf(card.value, running)} card={card.id} />
        {actions ? (
          <>
            <span className="flex-1" />
            {actions}
          </>
        ) : null}
      </div>
      {brief ? null : (
        <>
          {/* `data-agent-text`: the store's own sentence, quoted as written, not product copy. */}
          <ul data-agent-text="" className="flex flex-col gap-0.5 pl-6.5" aria-label="What approving does">
            {effectLines(card).map((line) => (
              <li key={line} className="type-copy-13 text-pretty text-text-2">
                {line}
              </li>
            ))}
          </ul>
          <Disclosure className="pl-6.5" summary="Show the graph change" buttonClassName="type-copy-12">
            {card.finding.rule_title ? <p className="mt-1.5 type-copy-12 text-text-2">Rule: {card.finding.rule_title}</p> : null}
            <GraphChangeBlock item={item} />
          </Disclosure>
        </>
      )}
    </article>
  );
}
