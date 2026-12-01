import { History, MessagesSquare, ShieldCheck } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import { Link } from "react-router";

import { Fact } from "@/components/fact";
import { StatusIcon, StatusPill } from "@/components/status";
import { Button } from "@/components/ui/button";
import { Disclosure, InfoMark } from "@/components/ui/popover";
import { Tooltip } from "@/components/ui/tooltip";
import { Money, RateWords, Share, ValueFigure } from "@/components/value";
import { DayBars, EvidenceButton, type DayBar } from "@/components/viz";
import { moneyOf, type CampusState } from "@/data/campus";
import { confidenceLabel, type Finding } from "@/data/model";
import type { InboxCard } from "@/data/contract";
import { approvalChange, changeLines, effectLines, figureOf, isRunning, placeParts, standingOf, statusOf, type Figure, type TodayItem } from "@/data/fields/today";
import { roleOf, usePrices, useRole } from "@/data/prefs";
import { cn } from "@/lib/cn";
import { day, dayYear, dollars, int, isoDay } from "@/lib/format";

const COOLING_TIP = "Thermal kWh: cooling delivered, not electricity.";

/** "kWh of cooling" with its glossary tooltip only where the word is explained (Review, Agent tab); cards print it plain. */
export function KwhCooling({ className, hint = false }: { className?: string; hint?: boolean }) {
  if (!hint) return <span className={className}>kWh of cooling</span>;
  return (
    <Tooltip label={COOLING_TIP}>
      <span tabIndex={0} className={cn("underline decoration-dotted decoration-text-3 underline-offset-2", className)}>
        kWh of cooling
      </span>
    </Tooltip>
  );
}

/** Building · floors, in one short line; the air units and room groups are in the tooltip. */
export function PlacePath({ finding, cs, className, full = false }: { finding: Finding; cs: CampusState; className?: string; full?: boolean }) {
  const { names, data } = cs;
  const zones = data.campus.zones.filter((z) => finding.zones.includes(z.id));
  const ahus = [...new Set(zones.map((z) => z.ahu).filter((x): x is string => Boolean(x)))];
  const floor = finding.floors[finding.floors.length - 1] ?? "";
  const to = `/explore?finding=${finding.id}&floor=${floor}`;
  const parts: { label: string; ids: string; to: string }[] = [
    { label: names.building(finding.building), ids: finding.building, to: `/explore?finding=${finding.id}&floor=none&building=${finding.building}` },
  ];
  if (finding.floors.length) parts.push({ label: names.floors(finding.floors), ids: finding.floors.join(", "), to });
  if (full && ahus.length) parts.push({ label: names.ahus(ahus), ids: ahus.join(", "), to });
  if (full && zones.length)
    parts.push({ label: `${String(zones.length)} room ${zones.length === 1 ? "group" : "groups"}`, ids: zones.map((z) => z.id).join(", "), to });
  return (
    <nav aria-label={`Where: ${finding.title}`} className={cn("flex min-w-0 flex-wrap items-center gap-x-1.5 type-copy-13 text-text-2", className)}>
      {parts.map((p, i) => (
        <Fragment key={p.label}>
          {i > 0 ? (
            <span aria-hidden className="text-text-3">
              ·
            </span>
          ) : null}
          <Tooltip label={p.ids}>
            <Link to={p.to} className="rounded-(--radius-sm) hover:text-accent hover:underline">
              {p.label}
            </Link>
          </Tooltip>
        </Fragment>
      ))}
    </nav>
  );
}

/** The rate stated plainly where money is explained, with the door to change it. */
export function AssumptionsText({ cs }: { cs: CampusState }) {
  const a = cs.facts.assumptions;
  const custom = usePrices().tariff !== null;
  return (
    <p className="type-copy-12 text-text-2">
      Money is at <RateWords tariff={a.tariff} custom={custom} />.{" "}
      <Link to="/settings#prices" className="text-text underline decoration-dotted underline-offset-2">
        Use your own rate
      </Link>
      . Cooling becomes electricity at the cooling plant at {a.plantKwPerTr} kW per ton; carbon at {a.grid} kg CO₂ per kWh.
    </p>
  );
}

/** The days behind a finding: break days against the closed-day line, or the days it happened. */
function wasteBars(
  cs: CampusState,
  finding: Finding,
): { bars: DayBar[]; baseline: number | null; label: string; note: string | null; ends?: [string, string] } {
  const ex = cs.facts.byBuilding.get(finding.building);
  if (finding.saving.kind !== "estimate" && finding.group === "needs-you" && ex?.perDay.length) {
    const first = ex.perDay[0]?.day ?? "";
    const last = ex.perDay[ex.perDay.length - 1]?.day ?? "";
    return {
      bars: ex.perDay.map((d) => ({ day: d.day, v: d.kwh, on: d.type === "break" })),
      baseline: ex.closedDay.value,
      label: `Cooling per day since term ended: ${ex.days.text} break days, each above a normal closed day.`,
      note: "each above a normal weekend day (dashed).",
      ends: [day(isoDay(first)), day(isoDay(last))],
    };
  }
  const days = finding.occurrence.days;
  const on = days.filter((d) => d.on).length;
  return {
    bars: days.map((d) => ({ day: d.day, v: 1, on: d.on })),
    baseline: null,
    label: `${finding.occurrence.caption}: ${String(on)} of ${String(days.length)} days`,
    note: `on ${String(on)} of the last ${String(days.length)} days`,
  };
}

/** What a figure rests on: how the year is worked out, what was measured so far, the share of the bill, the rate. */
export function FigureDetail({ cs, finding }: { cs: CampusState; finding: Finding }) {
  const { facts } = cs;
  const m = moneyOf(finding, facts);
  const ex = facts.byBuilding.get(finding.building) ?? facts.lh;
  const w = facts.windows.get(finding.id);
  const i1 = facts.i1;
  if (m.kind === "none") return <p className="type-copy-13 text-text">{m.why}</p>;
  return (
    <>
      {m.kind === "year" && m.soFar ? (
        <p className="type-copy-13 text-text">
          <Fact f={ex.elecPerDay} />
          &nbsp;kWh of electricity a break day so far, times the <Fact f={facts.breakYear} /> break days in the last 12 months: about <Money f={m.qar} /> a
          year. So far: <Fact f={m.soFar.kwh} />
          &nbsp;kWh over <Fact f={m.soFar.days} /> break days (<Fact f={ex.range} />) above a normal weekend day, <Share f={ex.share} /> of the building&rsquo;s
          cooling on those days.
        </p>
      ) : null}
      {(m.kind === "year" && !m.soFar) || m.kind === "saved" ? (
        i1 ? (
          <>
            <p className="type-copy-13 text-text">
              {m.kind === "year" ? "What the fix saved this year; while it is off, that saving is lost. " : null}
              <Fact f={i1.elec} />
              &nbsp;kWh of electricity, likely <Fact f={i1.elecLow} /> to <Fact f={i1.elecHigh} />, measured on the Lecture Hall&rsquo;s meter against the same
              days without the fix: <Share f={i1.share} /> less cooling. About <Money f={i1.qar} />.
            </p>
          </>
        ) : null
      ) : null}
      {m.kind === "window" && w ? (
        <p className="type-copy-13 text-text">
          <Fact f={w.elec} />
          &nbsp;kWh of electricity over the <Fact f={w.days} /> {w.dayWord} days it ran, {dayYear(isoDay(w.from))} to {dayYear(isoDay(w.to))}, about{" "}
          <Money f={w.qar} />. Waste that ended; no saving claimed.
        </p>
      ) : null}
      <AssumptionsText cs={cs} />
    </>
  );
}

/**
 * A card holds one figure in the chosen variant (money or share), its frame and how Barid knows it;
 * the energy, range and assumptions are one click away. `where`: Review also draws the day bars, captioned with dates.
 */
export function Headline({
  finding,
  cs,
  size = "md",
  where = "card",
  actions,
}: {
  finding: Finding;
  cs: CampusState;
  size?: "md" | "lg";
  where?: "card" | "review";
  actions?: ReactNode;
}) {
  const m = moneyOf(finding, cs.facts);
  const w = wasteBars(cs, finding);
  const showBars = where === "review" && m.kind === "year" && m.soFar !== null;
  const i1 = cs.facts.i1;
  // On the record a measured saving's range reads "likely A to B" under it; on a card, what was measured so far.
  const beside =
    where === "review" && m.kind === "saved" && i1 ? (
      <span className="type-copy-13 text-text-2 tabular">
        likely <Fact f={i1.elecLow} /> to <Fact f={i1.elecHigh} />
        &nbsp;kWh
      </span>
    ) : where === "card" && m.kind === "year" && m.soFar ? (
      <span className="type-copy-12 text-text-2 tabular">
        <Fact f={m.soFar.kwh} />
        &nbsp;kWh measured so far
      </span>
    ) : null;
  const figure = (
    <span className="flex flex-col gap-1">
      <span className="flex items-baseline gap-1.5">
        {/* Electricity leads; money follows once, small, on Review and the record. */}
        <ValueFigure m={m} id={finding.id} size={size} money={where === "review"} />
        <InfoMark label="About this figure" keep className="self-center">
          <FigureDetail cs={cs} finding={finding} />
        </InfoMark>
      </span>
      {beside}
    </span>
  );
  // On Review the bars sit under the figure with their sentence as a caption; "closed day" is said once.
  if (showBars)
    return (
      <div className="flex flex-col gap-2">
        {figure}
        <figure className="flex flex-col gap-1">
          <DayBars bars={w.bars} baseline={w.baseline} label={w.label} tone={finding.status === "fault" ? "fault" : "waste"} ends={w.ends} />
          {/* What was measured so far is said once, as the bars' caption, not as a second headline. */}
          {m.kind === "year" && m.soFar ? (
            <figcaption className="type-copy-12 text-text-2">
              <Fact f={m.soFar.kwh} />
              &nbsp;kWh measured over these <Fact f={m.soFar.days} /> break days, {w.note}
            </figcaption>
          ) : null}
        </figure>
      </div>
    );
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      {figure}
      {actions ? (
        <>
          <span className="flex-1" />
          {actions}
        </>
      ) : null}
    </div>
  );
}

/** On Review, the finding's metadata as words: how sure Barid is, the cold room groups, the evidence. */
export function ReviewMarks({
  finding,
  cs,
  openChip = false,
  cold: showCold = true,
  confidence = true,
}: {
  finding: Finding;
  cs: CampusState;
  openChip?: boolean;
  cold?: boolean;
  /** "Fairly sure" beside "Not proven yet" read as a contradiction, so Measured leaves it out. */
  confidence?: boolean;
}) {
  // The cold count is today's; the measured stage stands months later, so it leaves it out. Counted in rooms.
  const coldZones = new Set(finding.comfort.zones);
  const cold = showCold && finding.comfort.kind === "cold-empty" ? cs.data.campus.rooms.filter((r) => coldZones.has(r.zone)).length : 0;
  return (
    <>
      {confidence ? (
        <span className="type-copy-13 text-text-2">
          <span className="sr-only">Confidence: </span>
          {confidenceLabel(finding.judgment.confidence)}
        </span>
      ) : null}
      {cold ? (
        <span className="flex items-center gap-1.5 type-copy-13 text-text-2">
          <span aria-hidden className="size-1.5 rounded-(--radius-full) bg-cold-fg" />
          {cold} {cold === 1 ? "room" : "rooms"} too cold
          <span className="sr-only">while empty</span>
        </span>
      ) : null}
      <EvidenceButton runs={finding.runs} defs={cs.data.evidence.queries} openFirst={openChip} />
    </>
  );
}

/** Two roles, two notes: one compact row that opens to both notes. */
export function NotesRow({ notes, sample }: { notes: { role: string; at: string; text: string }[]; sample?: ReactNode }) {
  return (
    <Disclosure
      summary={
        <span className="flex items-center gap-1.5">
          <MessagesSquare aria-hidden className="size-(--icon-sm)" />
          {notes.length} notes disagree
        </span>
      }
      right={sample}
    >
      <ul className="mt-1.5 flex flex-col gap-1 border-l-2 border-border pl-3">
        {notes.map((n) => (
          <li key={n.role} className="type-copy-12 text-text-2">
            <span className="type-label-12 text-text">{n.role}</span> <span className="tabular text-text-3">{n.at}</span> · {n.text}
          </li>
        ))}
        <li className="type-copy-12 text-text-2">It stays open until one of you decides.</li>
      </ul>
    </Disclosure>
  );
}

export interface FindingCardProps {
  finding: Finding;
  cs: CampusState;
  /** "list": Today's card. "row": the dock's compact row; the selected row opens into a card. */
  variant?: "list" | "row";
  selected?: boolean;
  /** Selecting the card selects the finding everywhere. */
  onSelect?: () => void;
  onHover?: (hovering: boolean) => void;
  actions?: ReactNode;
  /** A line under the number for a state the store cannot hold (the reopened sample). */
  notes?: ReactNode;
  /** `data-tour` anchor for the first-run tour. */
  tour?: string | undefined;
  /** In a replay the amounts stand on the latest data, so the side panel's rows leave them out. */
  money?: boolean;
  className?: string;
}

/** A card holds title, place, one labelled number, at most one small labelled visual, and the action. */
export function FindingCard({ finding, cs, variant = "list", selected, onSelect, onHover, actions, notes, tour, money = true, className }: FindingCardProps) {
  const since = finding.firstSeen && finding.group !== "saved" ? day(finding.firstSeen) : null;
  if (variant === "row") {
    // In the side panel a finding is one line and one number; the selected one adds its one verb.
    const m = moneyOf(finding, cs.facts);
    const line = (
      <>
        <StatusIcon status={finding.status} className="mt-0.5" />
        {/* The panel shows the same headline as the card and Review: money, period, basis. */}
        <span className="flex min-w-0 flex-1 flex-col gap-1">
          <span id={`f-${finding.id}`} className="type-label-13 text-balance text-text">
            {finding.title}
          </span>
          {money && m.kind !== "none" ? <ValueFigure m={m} id={finding.id} size="sm" plain={!selected} /> : null}
        </span>
      </>
    );
    if (!selected)
      return (
        <button
          type="button"
          onClick={onSelect}
          className={cn(
            "flex w-full items-start gap-2.5 rounded-(--radius-md) border border-border-subtle bg-surface px-3 py-2.5 text-left hover:border-border-strong",
            className,
          )}
        >
          {line}
        </button>
      );
    return (
      <article
        aria-labelledby={`f-${finding.id}`}
        aria-current="true"
        className={cn("relative flex flex-col gap-2.5 rounded-(--radius-md) border border-border-strong bg-surface px-3 py-2.5", className)}
      >
        <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-(--radius-full) bg-accent" />
        <div className="flex items-start gap-2.5">{line}</div>
        {actions ? <div className="flex items-center justify-end gap-2">{actions}</div> : null}
      </article>
    );
  }
  return (
    <article
      data-tour={tour}
      aria-labelledby={`f-${finding.id}`}
      aria-current={selected ? "true" : undefined}
      onMouseEnter={onHover ? () => onHover(true) : undefined}
      onMouseLeave={onHover ? () => onHover(false) : undefined}
      className={cn(
        "relative flex flex-col gap-2.5 rounded-(--radius-md) border bg-surface px-4 pt-3.5 pb-3",
        selected ? "border-border-strong" : "border-border",
        className,
      )}
    >
      {selected ? <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-(--radius-full) bg-accent" /> : null}
      <header className="flex items-start gap-2.5">
        <StatusIcon status={finding.status} className="mt-0.5" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          {/* The title has the card's full width and wraps evenly; the date joins the place line. */}
          <h3 id={`f-${finding.id}`} className="type-heading-16 text-balance text-text">
            {finding.title}
          </h3>
          <div className="flex min-w-0 flex-wrap items-center gap-x-1.5">
            <PlacePath finding={finding} cs={cs} />
            {since ? (
              <span className="type-copy-13 whitespace-nowrap text-text-2 tabular">
                <span aria-hidden className="text-text-3">
                  ·{" "}
                </span>
                since {since}
              </span>
            ) : null}
          </div>
        </div>
      </header>
      <div className="pl-6.5">
        <Headline finding={finding} cs={cs} actions={actions} />
      </div>
      {notes ? <div className="pl-6.5">{notes}</div> : null}
    </article>
  );
}

export function FindingStatus({ finding }: { finding: Finding }) {
  return <StatusPill status={finding.status} />;
}

/** Buttons are verbs. */
export function ReviewButton({ id, size = "md" }: { id: string; size?: "sm" | "md" }) {
  return (
    <Link
      to={`/findings/${id}/review`}
      className={cn(
        "inline-flex items-center gap-2 rounded-(--radius-md) bg-accent-solid px-3 text-on-solid transition-colors duration-(--dur-1) hover:bg-accent-solid-hover",
        size === "md" ? "h-(--control) type-label-14" : "h-(--control-sm) type-label-13",
      )}
    >
      Review
    </Link>
  );
}

export { Button };

// ---------------------------------------------------------------- the store's cards (Today and Review)

/** Money for a store figure, in the viewer's currency: the store's price, or the viewer's own rate when set. */
export function StoreMoney({ kwh, qar, className }: { kwh: number; qar: number | null; className?: string }) {
  const { currency, tariff } = usePrices();
  const amount = tariff !== null ? kwh * tariff : qar;
  // Nothing to price says nothing: a zero estimate shows its kWh alone.
  if (!amount) return null;
  return <span className={cn("tabular whitespace-nowrap", className)}>{currency === "USD" ? `$${dollars(amount)}` : `QAR\u00a0${int(amount)}`}</span>;
}

/** What the store's figure rests on: its period, its range, its note, simulated or not. */
function StoreFigureDetail({ figure }: { figure: Figure }) {
  if (figure.kind === "none") return <p className="type-copy-13 text-text">{figure.note ?? "Barid has no way to estimate a saving for this finding."}</p>;
  return (
    <>
      <p className="type-copy-13 text-text">
        {int(figure.kwh)}&nbsp;kWh of electricity at the cooling plant, {figure.basis === "measured" ? "measured" : "an estimate"}
        {figure.period ? `, ${figure.period}` : ""}.
        {figure.low !== null && figure.high !== null ? ` Range ${int(figure.low)} to ${int(figure.high)}\u00a0kWh.` : ""}
      </p>
      {figure.note ? <p className="type-copy-13 text-text">{figure.note}</p> : null}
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
            {int(figure.kwh)}
          </span>{" "}
          <span className="type-copy-13 text-text-2" data-basis={figure.basis}>
            kWh{figure.frame ? " " : ""}
            {figure.frame ? <span data-headline-frame="">{figure.frame}</span> : null} · {figure.basis}
            {figure.simulated ? ", simulated" : ""}
          </span>
          {figure.low !== null && figure.high !== null ? (
            <span className="type-copy-12 text-text-3 tabular">
              range {int(figure.low)} to {int(figure.high)}
            </span>
          ) : null}
          <StoreMoney kwh={figure.kwh} qar={figure.qar} className="type-copy-12 text-text-3" />
        </>
      )}
      <InfoMark label="About this figure" keep className="self-center">
        <StoreFigureDetail figure={figure} />
      </InfoMark>
      {chip}
    </span>
  );
}

/** Building · floors · unit, each a way into Explore; the ids are in the tooltips. */
export function StorePlace({ item, className }: { item: TodayItem; className?: string }) {
  const { card, place } = item;
  const floor = place?.floors[0]?.id ?? "none";
  const to = `/explore?finding=${encodeURIComponent(card.id)}&floor=${floor}${place?.building ? `&building=${place.building.id}` : ""}`;
  return (
    <nav aria-label={`Where: ${card.title}`} className={cn("flex min-w-0 flex-wrap items-center gap-x-1.5 type-copy-13 text-text-2", className)}>
      {placeParts(item).map((p, i) => (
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
        <Tooltip label="A safety limit this rule protects">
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
            {place ?? <StorePlace item={item} />}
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
    </article>
  );
}
