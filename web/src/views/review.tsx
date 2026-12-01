import { ArrowLeft, Check, ChevronDown, ChevronRight, ChevronUp, CircleAlert, Clock, EyeOff, Undo2 } from "lucide-react";
import { Suspense, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { useFlags } from "@/app/flags";
import { AgentText } from "@/components/agent-text";
import { DismissDialog } from "@/components/dismiss-dialog";
import { ErrorBoundary } from "@/components/error-boundary";
import { FigureDetail, Headline, NotesRow, PlacePath, ReviewMarks } from "@/components/finding-card";
import { WindowChart } from "@/components/record-chart";
import { Fact } from "@/components/fact";
import { findingLanes } from "@/components/lanes/build";
import { EvidenceLanes } from "@/components/lanes/evidence-lanes";
import { MvChart } from "@/components/mv-chart";
import { PlayCaption } from "@/components/play-caption";
import { usePlay } from "@/components/use-play";
import { QueryChip } from "@/components/query-chip";
import { useTourState } from "@/components/tour-store";
import { Term } from "@/components/term";
import { Disclosure, InfoMark } from "@/components/ui/popover";
import { SetpointShift } from "@/components/viz";
import { StatusIcon, StatusPill } from "@/components/status";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { toast } from "@/components/ui/toast-store";
import { moneyOf, useCampus, type CampusState } from "@/data/campus";
import { currentRole, roleName, roleOf } from "@/data/prefs";
import { HOLD_FIX, STOPPED, stoppedOf } from "@/data/slip";
import { decide, undo, useDecisions, type Decision } from "@/data/decisions";
import type { Finding } from "@/data/model";
import { activeSchedule, pathOf, scheduleWords, type Hop } from "@/data/paths";
import { appliesOn, firstResultOn, onDay } from "@/data/applies";
import { registerOf, STANDING_WORD } from "@/data/register";
import { setViewTime, useNow } from "@/data/time";
import { cn } from "@/lib/cn";
import { tokenNumber } from "@/lib/tokens";
import { day, dayYear, one, time } from "@/lib/format";
import type { Focus } from "@/scene/contract";
import { buildSite } from "@/scene/layout";
import { TwinView } from "@/scene/twin-view";
import { StaleBanner } from "@/components/stale-banner";

/** 28 °C, 23.5 °C: whole degrees without a trailing zero. */
const deg = (n: number) => (Number.isInteger(n) ? String(n) : one(n));
const hhmm = (m: number | undefined) => `${String(Math.floor((m ?? 0) / 60)).padStart(2, "0")}:${String((m ?? 0) % 60).padStart(2, "0")}`;

// ---------------------------------------------------------------- the fix, per finding

interface DiffLine {
  mark: "~" | "+" | "=";
  field: string;
  now: string;
  after: string;
}

interface Fix {
  id: string;
  heading: string;
  body: ReactNode;
  diff: DiffLine[];
  note: string;
  approve: string;
  approved: string;
  applies: string;
  /** The day the change takes effect: the store's recorded start (I2), or the next break day; null when it waits for the site team. */
  appliesOn: string | null;
  effect: "measure-after" | "estimate";
  /** The fix drawn as a move on a temperature scale. */
  shift: { from: number; to: number; where: string };
}

/** Undo withdraws the decision and the work order; Barid never changes equipment. */
const UNDO_NOTE = "Barid keeps the old settings on record. Undo withdraws the decision and cancels the work order, until the site team applies it.";

/** Each fix restates the recommendation the agent wrote (interventions.json); values come from the store. */
function fixOf(cs: CampusState, finding: Finding): Fix | null {
  const { data, names } = cs;
  const c = data.campus;
  const zones = c.zones.filter((z) => finding.zones.includes(z.id));
  const ahus = [...new Set(zones.map((z) => z.ahu).filter((x): x is string => Boolean(x)))].sort();
  const sched = activeSchedule(c, ahus, new Date(cs.asOf.getTime() + 3 * 3_600_000).toISOString().slice(0, 10));
  const target = zones[0]?.setpoint_c ?? 23.5;
  const bName = names.building(finding.building);
  if (finding.id === "J-3b8f8a29288e") {
    const after = c.schedules.find((s) => s.id === "QA-DOH-LH:SCHEDULE:teaching_break_setback") as (typeof sched & { break_setback_c?: number }) | undefined;
    const setback = deg(after?.break_setback_c ?? 28);
    return {
      id: finding.intervention?.id ?? "I2",
      heading: `Hold empty ${bName} rooms at ${setback}\u00a0°C on break days`,
      body: (
        <>
          {names.ahus(ahus)} keep their break hours, {hhmm(sched?.break_start_min[0])} to {hhmm(sched?.break_end_min[0])}. On break days, room groups with no
          class, no booking and nobody in them are held at {setback}&nbsp;°C instead of {one(target)}&nbsp;°C.
        </>
      ),
      diff: [
        {
          mark: "~",
          field: `Timetable for ${names.ahus(ahus).toLowerCase()}`,
          now: scheduleWords(sched?.name),
          after: scheduleWords("teaching_break_setback"),
        },
        { mark: "+", field: "Empty rooms on break days", now: "No rule", after: `Hold at ${setback}\u00a0°C` },
        { mark: "=", field: "Break-day hours", now: `${hhmm(sched?.break_start_min[0])} to ${hhmm(sched?.break_end_min[0])}`, after: "Same" },
        { mark: "=", field: "Term hours", now: `${hhmm(sched?.term_start_min[0])} to ${hhmm(sched?.term_end_min[0])}`, after: "Same" },
        { mark: "=", field: "Ramadan hours", now: `${hhmm(sched?.ramadan_start_min[0])} to ${hhmm(sched?.ramadan_end_min[0])}`, after: "Same" },
        { mark: "=", field: "Foyer and first-floor breakout", now: `${one(target)}\u00a0°C`, after: "Same" },
      ],
      note: UNDO_NOTE,
      approve: "Approve",
      approved: `Empty rooms at ${setback}\u00a0°C on break days approved for ${names.ahus(ahus).toLowerCase()}`,
      applies: "from the next break day",
      appliesOn: appliesOn(cs, finding),
      effect: "measure-after",
      shift: { from: target, to: after?.break_setback_c ?? 28, where: "Empty rooms on break days" },
    };
  }
  if (finding.id === "J-e8ced5148a09") {
    const i1 = data.interventions.find((i) => i.id === "I1") as { param_standby_setpoint_c?: number; start?: string } | undefined;
    const sb = deg(i1?.param_standby_setpoint_c ?? 26);
    const where = zones.map((z) => names.zone(z.id)).join(" and ");
    return {
      id: "INT-e8ced5148a09",
      heading: `Hold the empty classrooms at ${sb}\u00a0°C again`,
      body: (
        <>
          In January you approved holding these rooms at {sb}&nbsp;°C, with outdoor air closed, whenever they have no class. On 21 Dec that stopped. Barid asks
          the site team to check the two air boxes for a manual override, set it back, and lock it.
        </>
      ),
      diff: [
        { mark: "~", field: `${where}, when empty`, now: "Cooled as if in use", after: `${sb}\u00a0°C, outdoor air closed` },
        { mark: "+", field: "Lock the setting", now: "No lock", after: "A timetable change or a reset cannot undo it" },
        { mark: "=", field: "Rooms with a class", now: `${one(target)}\u00a0°C`, after: "Same" },
      ],
      note: UNDO_NOTE,
      approve: "Approve",
      approved: `${sb}\u00a0°C for empty classrooms approved for ${where}`,
      applies: "when the site team confirms",
      appliesOn: null,
      effect: "estimate",
      shift: { from: target, to: i1?.param_standby_setpoint_c ?? 26, where: "Empty classrooms" },
    };
  }
  if (finding.id === "J-32793b7bbe65") {
    const lhFinding = cs.findings.find((f) => f.id === "J-3b8f8a29288e");
    const lhStart = lhFinding ? appliesOn(cs, lhFinding) : null;
    return {
      id: "INT-32793b7bbe65",
      heading: `Hold empty ${bName} rooms at 28\u00a0°C on break days`,
      body: (
        <>
          The same break-day change as the Lecture Hall, for {names.building(finding.building)} {names.ahus(ahus).toLowerCase()} and its room groups. Barid
          suggests doing this after the Lecture Hall, so it applies on {onDay(appliesOn(cs, finding))}, the first break day after the Lecture Hall&rsquo;s
          change on {onDay(lhStart)}.
        </>
      ),
      diff: [
        {
          mark: "~",
          field: `Timetable for ${names.ahus(ahus).toLowerCase()}`,
          now: scheduleWords(sched?.name),
          after: scheduleWords("teaching_break_setback"),
        },
        { mark: "+", field: "Empty rooms on break days", now: "No rule", after: "Hold at 28\u00a0°C" },
        { mark: "=", field: "Break-day hours", now: `${hhmm(sched?.break_start_min[0])} to ${hhmm(sched?.break_end_min[0])}`, after: "Same" },
      ],
      note: UNDO_NOTE,
      approve: "Approve",
      approved: `Empty rooms at 28\u00a0°C on break days approved for ${names.building(finding.building)} ${names.ahus(ahus).toLowerCase()}`,
      applies: "from the next break day",
      appliesOn: appliesOn(cs, finding),
      effect: "measure-after",
      shift: { from: target, to: 28, where: "Empty rooms on break days" },
    };
  }
  return null;
}

// ---------------------------------------------------------------- pieces

function Step({
  n,
  label,
  date,
  state,
  planned = false,
}: {
  n: number;
  label: string;
  date?: string | undefined;
  state: "done" | "current" | "next";
  planned?: boolean;
}) {
  return (
    // A done step drops its date (it stays in the accessible name), so the stepper fits one row in every state.
    <span className="flex items-center gap-1.5" aria-current={state === "current" ? "step" : undefined}>
      <span
        className={cn(
          "inline-flex size-5 items-center justify-center rounded-(--radius-full) type-label-12 tabular",
          state === "done" ? "bg-overlay text-text" : state === "current" ? "bg-accent-solid text-on-solid" : "border border-border text-text-3",
        )}
      >
        {state === "done" ? <Check aria-hidden className="size-(--icon-sm)" /> : n}
      </span>
      <span className={cn("type-label-13 whitespace-nowrap", state === "next" ? "text-text-3" : "text-text")}>{label}</span>
      {date && state !== "done" ? (
        <span data-planned={planned ? "" : undefined} className="type-copy-12 whitespace-nowrap tabular text-text-2">
          {date}
        </span>
      ) : null}
      {date && state === "done" ? <span className="sr-only">{date}</span> : null}
    </span>
  );
}

interface StepDef {
  label: string;
  date?: string | undefined;
  state: "done" | "current" | "next";
  planned?: boolean;
}

function Lifecycle({ cs, finding, decision, appliesOn: on }: { cs: CampusState; finding: Finding; decision: Decision | undefined; appliesOn: string | null }) {
  const found: StepDef = { label: "Found", date: finding.firstSeen ? day(finding.firstSeen) : undefined, state: "done" };
  // After Approve the last step is being measured, dated by the first result the calendar allows.
  const first = firstResultOn(cs, finding);
  const items: StepDef[] =
    decision?.kind === "approved"
      ? [
          found,
          // Ruling 3: approved is the current step; nothing is applied or measured yet.
          { label: "Approved", date: "", state: "current" },
          { label: "Applies", date: on ? onDay(on) : "on confirmation", state: "next", planned: true },
          { label: "Being measured", date: first ? `result ${day(new Date(`${first}T12:00:00+03:00`))}` : undefined, state: "next", planned: true },
        ]
      : decision?.kind === "dismissed"
        ? [found, { label: "Dismissed", date: time(decision.at), state: "done" }]
        : [found, { label: "Review", date: "now", state: "current" }, { label: "Applies", state: "next" }, { label: "Being measured", state: "next" }];
  return (
    <ol aria-label="Progress" className="flex items-center gap-1.5 max-tablet:flex-wrap max-tablet:gap-y-1">
      {items.map((s, i) => (
        <li key={s.label} className="flex items-center gap-1.5">
          {i > 0 ? <span aria-hidden className="h-px w-4 bg-border" /> : null}
          <Step n={i + 1} label={s.label} date={s.date} state={s.state} planned={s.planned ?? false} />
        </li>
      ))}
    </ol>
  );
}

/**
 * "Why Barid thinks so": numbered hops, each a name and one short fact. Hover highlights the hop in 3D;
 * focus or Play opens the rest: the ids, the full fact and the query.
 */
function Hops({
  cs,
  hops,
  active,
  playing,
  onHover,
}: {
  cs: CampusState;
  hops: Hop[];
  active: number | null;
  playing: number | null;
  onHover: (n: number | null) => void;
}) {
  const list = useRef<HTMLOListElement>(null);
  const [focused, setFocused] = useState<number | null>(null);
  const open = playing ?? focused;
  // While playing, the hop list follows the model (the caption on the canvas is compact here).
  useEffect(() => {
    if (playing === null) return;
    list.current
      ?.querySelector(`[data-hop="${String(playing)}"]`)
      ?.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [playing]);
  return (
    <ol ref={list} className="flex flex-col" aria-label="Why: the path from plant to timetable">
      {hops.map((h, i) => (
        <li
          key={h.n}
          onMouseEnter={() => {
            onHover(h.n);
          }}
          onMouseLeave={() => {
            onHover(null);
          }}
          onFocus={() => {
            onHover(h.n);
            setFocused(h.n);
          }}
          onBlur={(e) => {
            if (e.currentTarget.contains(e.relatedTarget)) return;
            onHover(null);
            setFocused(null);
          }}
          tabIndex={0}
          data-hop={h.n}
          aria-current={active === h.n ? "step" : undefined}
          className={cn("relative flex gap-3 rounded-(--radius-md) px-2 py-2", active === h.n ? "bg-accent-subtle" : "hover:bg-hover")}
        >
          {i < hops.length - 1 ? <span aria-hidden className="absolute top-8 -bottom-2 left-[calc(var(--space-unit)*2+var(--hop)/2)] w-px bg-accent" /> : null}
          <span className="relative z-10 inline-flex size-(--hop) shrink-0 items-center justify-center rounded-(--radius-full) border-2 border-accent bg-bg type-label-12 tabular text-text">
            {h.n}
          </span>
          <div className="flex min-w-0 flex-col gap-0.5">
            <p className="type-label-13 text-text">
              {h.role === "zones" ? (
                <Term k="room group" className="text-text">
                  {h.title}
                </Term>
              ) : (
                h.title
              )}
            </p>
            <p className="type-copy-12 text-text-2">{open === h.n ? h.fact : h.short}</p>
            {open === h.n ? (
              <div className="mt-1 flex flex-col items-start gap-1.5">
                {h.run ? (
                  <QueryChip run={h.run} def={cs.data.evidence.queries[h.run.query]} />
                ) : (
                  <span className="type-copy-12 text-text-2">From the building graph</span>
                )}
              </div>
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  );
}

function SheetSection({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="flex flex-col gap-2.5 px-5 py-4">
      <div className="flex items-center gap-1.5">
        <h3 className="type-label-13 text-text-2">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

/** Only what changes; the settings that stay the same fold away. Neutral glyphs, never status colours. */
function Diff({ lines, after = "After" }: { lines: DiffLine[]; after?: string }) {
  const word = { "~": "Changes", "+": "Added", "=": "Unchanged" } as const;
  const changed = lines.filter((l) => l.mark !== "=");
  const same = lines.filter((l) => l.mark === "=");
  const row = (l: DiffLine) => (
    <tr key={l.field} className="border-t border-border-subtle align-top">
      {/* The "~" and "+" glyphs read as riddles; the Now and After columns show the change, screen readers hear the word. */}
      <td className={cn("py-2 pr-3 type-copy-13", l.mark === "=" ? "text-text-2" : "text-text")}>
        <span className="sr-only">{word[l.mark]}: </span>
        {l.field}
      </td>
      <td className={cn("py-2 pr-3 type-copy-13", l.mark === "=" ? "text-text-3" : "text-text-2")}>{l.now}</td>
      <td className={cn("py-2 type-copy-13", l.mark === "=" ? "text-text-3" : "text-text")}>{l.after}</td>
    </tr>
  );
  const head = (
    <thead>
      <tr className="type-copy-12 text-text-2">
        <th className="pb-1.5 text-left font-normal">Setting</th>
        <th className="pb-1.5 text-left font-normal">Now</th>
        <th className="pb-1.5 text-left font-normal">{after}</th>
      </tr>
    </thead>
  );
  return (
    <div className="flex flex-col gap-1">
      <table className="w-full table-fixed border-collapse">
        {head}
        <tbody>{changed.map(row)}</tbody>
      </table>
      {same.length ? (
        <Disclosure summary={`${String(same.length)} ${same.length === 1 ? "setting stays" : "settings stay"} the same`} buttonClassName="type-copy-12">
          <table className="w-full table-fixed border-collapse">
            <tbody>{same.map(row)}</tbody>
          </table>
        </Disclosure>
      ) : null}
    </div>
  );
}

/**
 * What approving targets, in one line: the same yearly figure as the headline, as a
 * ceiling. The fix that stopped working targets its own measured saving.
 */
function ExpectedEffect({ cs, finding }: { cs: CampusState; finding: Finding }) {
  const m = moneyOf(finding, cs.facts);
  if (m.kind === "none") return null;
  return (
    <p className="flex flex-wrap items-baseline gap-x-1.5 type-copy-13 text-text-2">
      <span className="type-label-14 text-text tabular">
        {m.soFar ? "Up to " : null}
        <Fact f={m.kwh} />
        &nbsp;kWh
      </span>
      {m.soFar ? "a year, measured once it applies" : "a year back, as measured this year"}
    </p>
  );
}

function ReviewSheet({
  cs,
  finding,
  fix,
  decision,
  onDismiss,
  next,
}: {
  cs: CampusState;
  finding: Finding;
  fix: Fix;
  decision: Decision | undefined;
  onDismiss: () => void;
  next: Finding | undefined;
}) {
  const [note, setNote] = useState("");
  const [noteOpen, setNoteOpen] = useState(false);
  const target = cs.data.campus.zones.find((z) => finding.zones.includes(z.id))?.setpoint_c ?? 23.5;
  const approve = () => {
    decide(finding.id, { kind: "approved", at: cs.asOf });
    toast(fix.approved, () => {
      undo(finding.id);
    });
  };
  const when = fix.appliesOn ? `Applies ${onDay(fix.appliesOn)}` : "Applies when the site team confirms";
  return (
    <aside aria-label="Review the fix" className="flex w-(--sheet-w) shrink-0 flex-col border-l border-border bg-surface max-tablet:w-full max-tablet:border-t max-tablet:border-l-0">
      <header className="flex flex-col gap-4 px-5 pt-5 pb-4">
        <div className="flex flex-col gap-1">
          <span className="type-copy-12 text-text-2">{decision?.kind === "approved" ? "Approved fix" : "Proposed fix"}</span>
          <h2 className="type-heading-20 text-text">{fix.heading}</h2>
        </div>
        <SetpointShift from={fix.shift.from} to={fix.shift.to} where={fix.shift.where} />
        <p className="flex items-center gap-1.5 type-copy-13 text-text-2">
          <Clock aria-hidden className="size-(--icon-sm) text-text-3" />
          <span data-planned="">{when}</span> · Undo until then
          <InfoMark label="About this fix" keep>
            <p className="type-copy-13 text-text">{fix.body}</p>
            <p>{fix.note}</p>
            <p className="type-copy-12 text-text-2">
              In this demo the simulated building applies the change {fix.appliesOn ? `on ${onDay(fix.appliesOn)}` : "when the site team confirms"}.
            </p>
          </InfoMark>
        </p>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto max-tablet:flex-none max-tablet:overflow-visible" tabIndex={0} aria-label="Sheet content">
        <SheetSection title="What changes">
          <Diff lines={fix.diff} after={decision?.kind === "approved" ? "After it applies" : "After"} />
        </SheetSection>

        <SheetSection
          title="Expected effect"
          aside={
            <InfoMark label="How Barid measures the effect" keep>
              <FigureDetail cs={cs} finding={finding} />
            </InfoMark>
          }
        >
          <ExpectedEffect cs={cs} finding={finding} />
        </SheetSection>

        <SheetSection
          title="Comfort"
          aside={
            <InfoMark label="About comfort">
              Rooms with a class, a booking or people keep {one(target)}&nbsp;°C.
              {finding.comfort.kind === "cold-empty" ? " Today the empty rooms are below target with nobody in them." : ""}
            </InfoMark>
          }
        >
          <p className="flex items-center gap-2 type-copy-13 text-text">
            <StatusIcon status="ok" size="sm" />
            No occupied room changes
          </p>
        </SheetSection>

        <section className="px-5 py-3">
          <Disclosure summary="Decision record">
            <pre className="mt-2 overflow-x-auto rounded-(--radius-md) bg-bg p-3 type-mono-12 text-text-2">
              {[
                `fix            ${fix.id}`,
                `decided by     ${decision ? roleOf(decision.by ?? currentRole()).name : roleOf(currentRole()).name}`,
                `decided at     ${decision ? `${dayYear(decision.at)} ${time(decision.at)} +03` : "on approval"}`,
                `finding        ${finding.id}`,
                ...finding.runs.map((r, k) => `${k === 0 ? "evidence" : "        "}       ${r.rows_hash.slice(0, 19)}…  ${r.query}`),
              ].join("\n")}
            </pre>
          </Disclosure>
        </section>

        {!decision && !noteOpen ? (
          <section className="px-5 pt-1 pb-4">
            <button
              type="button"
              onClick={() => {
                setNoteOpen(true);
              }}
              className="rounded-(--radius-sm) type-label-13 text-accent hover:underline"
            >
              Add a note
            </button>
          </section>
        ) : null}
        {!decision && noteOpen ? (
          <section className="flex flex-col gap-2 px-5 pt-2 pb-4">
            <label htmlFor="note" className="type-label-13 text-text-2">
              Note
            </label>
            <textarea
              autoFocus
              id="note"
              rows={2}
              value={note}
              onChange={(e) => {
                setNote(e.target.value);
              }}
              placeholder="Optional, for the audit trail"
              className="resize-none rounded-(--radius-md) border border-border-strong bg-bg px-3 py-2 type-copy-13 text-text outline-none placeholder:text-text-3 focus:border-accent"
            />
          </section>
        ) : null}
      </div>
      {decision ? (
        <footer className="flex flex-col gap-2 border-t border-border px-5 py-3">
          <div role="status" className="contents">
            <div className="flex items-center gap-2">
              <Check aria-hidden className="size-(--icon) text-text-2" />
              <span className="flex-1 type-label-14 text-text">
                {decision.kind === "approved" ? (
                  <>
                    Approved {time(decision.at)} · <span data-planned="">{fix.appliesOn ? `applies ${onDay(fix.appliesOn)}` : "applies on confirmation"}</span>
                  </>
                ) : (
                  <span data-planned="">Dismissed until {decision.until ?? "the break ends"}</span>
                )}
              </span>
              <Button
                variant="ghost"
                icon={<Undo2 aria-hidden className="size-(--icon-sm)" />}
                onClick={() => {
                  undo(finding.id);
                  toast(decision.kind === "approved" ? "Approval undone. Nothing was changed in the building." : "Dismissal undone.");
                }}
              >
                Undo
              </Button>
            </div>
            <p className="type-copy-12 text-text-2">
              {decision.kind === "approved" ? (
                <>
                  The site team has a work order. {/* While this one is measured, the proof is a measurement that already finished. */}
                  <Link to={`/findings/${HOLD_FIX}/review`} className="text-accent underline underline-offset-2">
                    See a finished measurement
                  </Link>
                </>
              ) : (
                `Reason saved: ${decision.reason ?? ""}.`
              )}
            </p>
          </div>
          <div className="flex justify-end gap-2">
            <Link
              to="/today"
              className="inline-flex h-(--control) items-center rounded-(--radius-md) px-3 type-label-14 text-text-2 hover:bg-hover hover:text-text"
            >
              Today
            </Link>
            {next ? (
              <Link
                to={`/findings/${next.id}/review`}
                className="inline-flex h-(--control) items-center gap-1.5 rounded-(--radius-md) bg-accent-solid px-3 type-label-14 text-on-solid hover:bg-accent-solid-hover"
              >
                Next
                <ChevronRight aria-hidden className="size-(--icon)" />
              </Link>
            ) : null}
          </div>
        </footer>
      ) : (
        <footer className="flex flex-col gap-2.5 border-t border-border px-5 py-3">
          {/* The one sentence on what approving does. */}
          <p className="type-copy-12 text-text-2">Approving sends the site team a work order. Barid never changes equipment itself.</p>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={onDismiss}>
              Dismiss
            </Button>
            <span className="flex-1" />
            <Button data-tour="approve" variant="primary" onClick={approve}>
              {fix.approve}
            </Button>
          </div>
        </footer>
      )}
    </aside>
  );
}

// ---------------------------------------------------------------- page

function ReviewReady() {
  const cs = useCampus();
  const { data, facts, names } = cs;
  const flags = useFlags();
  const navigate = useNavigate();
  const { id = "J-3b8f8a29288e" } = useParams();
  const [params, setParams] = useSearchParams();
  const decisions = useDecisions();
  const now = useNow(data);
  const site = useMemo(() => buildSite(data.campus, cs.twin), [data, cs.twin]);
  const finding = cs.findings.find((f) => f.id === id);
  const hops = useMemo(() => (finding ? pathOf(data, finding, names, facts) : []), [data, finding, names, facts]);
  const lanes = useMemo(() => (finding ? findingLanes(data, facts, names, finding, null) : null), [data, facts, names, finding]);
  const fix = useMemo(() => (finding ? fixOf(cs, finding) : null), [cs, finding]);
  const play = usePlay(hops.length);
  const playRole = play.active !== null ? hops.find((h) => h.n === play.active)?.role : undefined;
  const lanesHighlight = playRole === "zones" || playRole === "rooms" ? "waste" : playRole === "timetable" ? "calendar" : null;
  const [hoverHop, setHoverHop] = useState<number | null>(null);
  const tour = useTourState();
  const needs = cs.needs;
  const pos = needs.findIndex((f) => f.id === id);
  // The count matches the Inbox badge: a finding you approved or dismissed no longer needs you.
  const open = needs.filter((f) => !decisions.has(f.id));
  const openPos = open.findIndex((f) => f.id === id);
  const prev = pos > 0 ? needs[pos - 1] : undefined;
  const next = pos >= 0 && pos < needs.length - 1 ? needs[pos + 1] : undefined;
  const dismissOpen = flags.dialog === "dismiss";
  const decision = finding ? decisions.get(finding.id) : undefined;
  // Review goes back to Today, to the view it was opened from ("Needs you" or "All").
  // The back link returns to where the record was opened (Today, Savings or Audit), never a dead end.
  const from = params.get("from");
  const back =
    from === "all"
      ? { to: "/today?list=all", label: "Today" }
      : from === "savings"
        ? { to: "/savings", label: "Savings" }
        : from === "audit"
          ? { to: `/audit?finding=${id}`, label: "Audit" }
          : { to: "/today", label: "Today" };
  const setDismiss = (o: boolean) => {
    const n = new URLSearchParams(params);
    if (o) n.set("dialog", "dismiss");
    else n.delete("dialog");
    setParams(n, { replace: true });
  };

  // A photograph of the approved state (?decided=approved) without clicking.
  const seeded = params.get("decided");
  useEffect(() => {
    if (finding && seeded === "approved" && !decisions.has(finding.id)) decide(finding.id, { kind: "approved", at: cs.asOf });
  }, [finding, seeded, decisions, cs.asOf]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLElement && e.target.closest("input, textarea, [role=dialog]")) return;
      if (e.key === "j" && next) void navigate(`/findings/${next.id}/review`);
      else if (e.key === "k" && prev) void navigate(`/findings/${prev.id}/review`);
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [next, prev, navigate]);

  if (!finding) {
    return (
      <EmptyState
        className="flex-1"
        icon={CircleAlert}
        title="Finding not found"
        level={1}
        body="It may have been resolved or dismissed. Open Today to see what needs you."
      />
    );
  }
  if (!fix) return <RecordView cs={cs} finding={finding} back={back} openChip={flags.dialog === "query"} />;

  const j = finding.judgment;
  const ahus = [...new Set(data.campus.zones.filter((z) => finding.zones.includes(z.id)).map((z) => z.ahu ?? ""))].filter(Boolean);
  const focus: Focus = { id: finding.id, status: finding.status, building: finding.building, floors: finding.floors, zones: finding.zones, ahus };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <StaleBanner asOf={cs.asOf} />
      <div className="flex min-h-0 flex-1 max-tablet:flex-col max-tablet:overflow-y-auto">
        <div className="min-w-0 flex-1 overflow-y-auto max-tablet:flex-none max-tablet:overflow-visible">
          <div className="flex flex-col gap-5 px-6 pt-4 pb-10 max-tablet:px-4">
            <div className="flex min-h-8 items-center gap-x-2 max-tablet:flex-wrap max-tablet:gap-y-2">
              <BackLink back={back} />
              {pos >= 0 ? (
                <>
                  <span className="type-copy-12 whitespace-nowrap tabular text-text-2">
                    {openPos >= 0 ? `${String(openPos + 1)} of ${String(open.length)}` : open.length > 0 ? `${String(open.length)} left` : "None left"}
                  </span>
                  <IconButton
                    label="Previous finding"
                    shortcut="K"
                    size="sm"
                    disabled={!prev}
                    onClick={() => {
                      if (prev) void navigate(`/findings/${prev.id}/review`);
                    }}
                  >
                    <ChevronUp className="size-(--icon)" />
                  </IconButton>
                  <IconButton
                    label="Next finding"
                    shortcut="J"
                    size="sm"
                    disabled={!next}
                    onClick={() => {
                      if (next) void navigate(`/findings/${next.id}/review`);
                    }}
                  >
                    <ChevronDown className="size-(--icon)" />
                  </IconButton>
                </>
              ) : null}
              <span className="ml-auto max-tablet:ml-0 max-tablet:w-full">
                <Lifecycle cs={cs} finding={finding} decision={decision} appliesOn={fix.appliesOn} />
              </span>
            </div>

            <header className="flex flex-col gap-3">
              <div className="flex items-start gap-3">
                {decision?.kind === "approved" ? (
                  <Clock aria-hidden className="mt-1 size-(--icon-lg) shrink-0 text-text-2" />
                ) : (
                  <StatusIcon status={!decision ? finding.status : "verify"} size="lg" className="mt-1" />
                )}
                <div className="flex min-w-0 flex-col gap-1">
                  <h1 className="type-heading-24 text-balance text-text">{finding.title}</h1>
                  <PlacePath finding={finding} cs={cs} />
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pl-8">
                {decision?.kind === "approved" ? (
                  <span className="inline-flex h-5 items-center gap-1 rounded-(--radius-full) bg-overlay px-2 type-label-12 text-text">
                    <Clock aria-hidden className="size-(--icon-sm) text-text-2" />
                    Approved · <span data-planned="">{fix.appliesOn ? `applies ${onDay(fix.appliesOn)}` : "waits for the site team"}</span>
                  </span>
                ) : (
                  <StatusPill status={finding.status} />
                )}
                <ReviewMarks finding={finding} cs={cs} openChip={flags.dialog === "query"} />
                <span className="type-copy-12 text-text-2 tabular">since {finding.firstSeen ? day(finding.firstSeen) : ""}</span>
              </div>
              <div className="flex flex-col gap-2 pl-8">
                <Headline finding={finding} cs={cs} size="lg" where="review" />
                {/* The fix that stopped working links to its own record, a measurement that finished. */}
                {finding.id === STOPPED ? (
                  <Link to={`/findings/${HOLD_FIX}/review`} className="w-fit type-copy-13 text-accent underline underline-offset-2">
                    See the fix&rsquo;s measured saving
                  </Link>
                ) : null}
                {cs.data.annotations.notes[finding.id] ? <NotesRow notes={cs.data.annotations.notes[finding.id] ?? []} /> : null}
              </div>
            </header>

            <section aria-labelledby="why" className="flex flex-col gap-3">
              <div className="flex items-center justify-between gap-4">
                <h2 id="why" className="flex items-center gap-1.5 type-label-14 text-text">
                  From the plant to empty rooms
                  <InfoMark label="About this view">
                    Schematic, not to scale: the plant&rsquo;s position is not in Barid&rsquo;s data. Hover or focus a step to find it.
                  </InfoMark>
                </h2>
                <Button data-tour="play" variant="secondary" size="sm" onClick={play.active === null ? play.start : play.stop}>
                  {play.active === null ? "Show why" : "Stop"}
                </Button>
              </div>
              <div className="grid grid-cols-[1fr_var(--hop-list-w)] overflow-hidden rounded-(--radius-md) border border-border bg-surface max-tablet:grid-cols-1">
                <div data-tour="why-model" className="min-w-0">
                  <TwinView
                    className="h-full min-h-(--why-model-h)"
                    site={site}
                    selection={{ building: finding.building, floor: null }}
                    camera={flags.camera}
                    level="building"
                    mode="path"
                    focus={focus}
                    hops={hops}
                    activeHop={play.active}
                    hoverHop={hoverHop}
                    followHop={play.active !== null}
                    // The compact play caption sits top-left: frame each hop below it.
                    // While tour step 3 sits on the model's upper half, the model frames below it.
                    insets={{
                      top:
                        play.active !== null ? tokenNumber("control-sm") + tokenNumber("space-unit") * 8 : tour.step === 2 ? tokenNumber("space-unit") * 44 : 0,
                      right: 0,
                      bottom: 0,
                      left: 0,
                    }}
                    chrome={false}
                    label={`${names.building(finding.building)} with its floors separated. The path runs from the cooling plant to the building's cooling station, to ${names.ahus(ahus).toLowerCase()} and into ${String(finding.zones.length)} room groups.`}
                  >
                    {play.active !== null ? <PlayCaption hops={hops} play={play} compact /> : null}
                  </TwinView>
                </div>
                {/* The card grows with its hops (no clipped last hop); the model stretches to match. */}
                <div className="border-l border-border-subtle p-2">
                  <Hops cs={cs} hops={hops} active={play.active ?? hoverHop} playing={play.active} onHover={setHoverHop} />
                </div>
              </div>
            </section>

            <section aria-labelledby="evidence" className="flex flex-col gap-2">
              <h2 id="evidence" className="flex items-center gap-1.5 type-label-14 text-text">
                {lanes ? lanes.takeaway : "Evidence"}
                {lanes ? (
                  <InfoMark label="About this evidence">
                    <span className="type-copy-13 text-text">{lanes.headline}</span> Hourly · {lanes.place}.
                  </InfoMark>
                ) : null}
              </h2>
              {lanes ? (
                <>
                  <div className="overflow-hidden rounded-(--radius-md) border border-border bg-surface">
                    <EvidenceLanes set={lanes} now={now.t.getTime()} onTime={setViewTime} highlight={lanesHighlight} />
                  </div>
                </>
              ) : (
                <p className="type-copy-13 text-text-2">This finding has no hourly lanes yet. Its query chips hold the evidence.</p>
              )}
            </section>

            <section aria-label="What the agent wrote">
              <Disclosure summary="What the agent wrote" buttonClassName="type-label-14">
                <AgentText cs={cs} text={j.claim} className="mt-2 max-w-(--measure)" />
              </Disclosure>
            </section>
          </div>
        </div>
        <ReviewSheet
          cs={cs}
          finding={finding}
          fix={fix}
          decision={decision}
          next={next}
          onDismiss={() => {
            setDismiss(true);
          }}
        />
        <DismissDialog
          finding={finding}
          open={dismissOpen}
          onOpenChange={setDismiss}
          onConfirm={(reason, until) => {
            decide(finding.id, { kind: "dismissed", at: cs.asOf, reason, until });
            setDismiss(false);
            toast(`Dismissed until ${until}. Reason saved: ${reason}.`, () => {
              undo(finding.id);
            });
          }}
        />
      </div>
    </div>
  );
}

function BackLink({ back }: { back: { to: string; label: string } }) {
  return (
    <Link
      to={back.to}
      className="inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) pr-2 pl-1 type-label-13 text-text-2 hover:bg-hover hover:text-text"
    >
      <ArrowLeft aria-hidden className="size-(--icon)" />
      {back.label}
    </Link>
  );
}

/**
 * A fixed, verified or dismissed finding opens as a record in Review's shape: the figure, a picture
 * of what happened (the days the fault ran, or the fix's expected against metered use), and the outcome in a side sheet
 * with its dates. What the agent wrote is one click away, not a wall of text.
 */
function RecordView({ cs, finding, back, openChip }: { cs: CampusState; finding: Finding; back: { to: string; label: string }; openChip: boolean }) {
  const decisions = useDecisions();
  const row = registerOf(cs, decisions).find((r) => r.finding.id === finding.id);
  const standing = row?.standing ?? "fixed";
  const sample = finding.group === "dismissed" && !decisions.has(finding.id);
  const mine = decisions.get(finding.id);
  const w = cs.facts.windows.get(finding.id);
  const verified = finding.group === "saved";
  const i1 = cs.facts.i1;
  const tone = finding.status === "fault" ? "fault" : "waste";
  const stopped = verified ? stoppedOf(cs) : null;
  const steps: { label: string; date: string; note?: ReactNode }[] = [
    ...(finding.firstSeen ? [{ label: "Found", date: dayYear(finding.firstSeen) }] : []),
    ...(verified && i1
      ? [
          { label: "Fix applied", date: dayYear(new Date(i1.start.text)) },
          // "verified" is the fix's state, a dated step, never a word beside a range.
          { label: "Saving verified", date: dayYear(new Date(i1.end.text)) },
          ...(stopped
            ? [
                {
                  label: "Stopped working",
                  date: dayYear(cs.findings.find((x) => x.id === stopped.id)?.firstSeen ?? cs.asOf),
                  note: (
                    <Link to={`/findings/${stopped.id}/review`} className="text-accent underline underline-offset-2">
                      Review
                    </Link>
                  ),
                },
              ]
            : []),
        ]
      : standing === "fixed"
        ? [{ label: "Fault stopped", date: row?.date ? dayYear(row.date) : "" }]
        : standing === "dismissed"
          ? [
              {
                label: `Dismissed by ${sample ? cs.data.annotations.dismissed.by.toLowerCase() : roleName(mine?.by)}`,
                date: sample ? cs.data.annotations.dismissed.at : mine ? `${dayYear(mine.at)}, ${time(mine.at)}` : "",
                note: (
                  <>
                    <span className="text-text">{sample ? cs.data.annotations.dismissed.reason : (mine?.reason ?? "")}</span> · until{" "}
                    <span className="tabular">{sample ? cs.data.annotations.dismissed.until : (mine?.until ?? "")}</span>
                  </>
                ),
              },
            ]
          : []),
  ];
  return (
    <div className="flex min-h-0 flex-1 max-tablet:flex-col max-tablet:overflow-y-auto">
      <div className="min-w-0 flex-1 overflow-y-auto max-tablet:flex-none max-tablet:overflow-visible">
        <div className="flex max-w-(--content-max) flex-col gap-6 px-6 pt-4 pb-10 max-tablet:px-4">
          <div className="flex min-h-8 items-center">
            <BackLink back={back} />
          </div>
          <header className="flex flex-col gap-3">
            <div className="flex items-start gap-3">
              {standing === "dismissed" ? (
                <EyeOff aria-hidden className="mt-1 size-(--icon-lg) shrink-0 text-text-3" />
              ) : (
                <Check aria-hidden className="mt-1 size-(--icon-lg) shrink-0 text-text-2" />
              )}
              <div className="flex min-w-0 flex-col gap-1">
                <h1 className="type-heading-24 text-balance text-text">{finding.title}</h1>
                <PlacePath finding={finding} cs={cs} />
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pl-8">
              <span className="inline-flex h-5 items-center rounded-(--radius-full) bg-overlay px-2 type-label-12 text-text">{row?.dateText}</span>
              <ReviewMarks finding={finding} cs={cs} openChip={openChip} cold={false} />
            </div>
            <div className="pl-8">
              <Headline finding={finding} cs={cs} size="lg" where="review" />
            </div>
          </header>
          {w ? (
            <section aria-label="What happened" className="rounded-(--radius-md) border border-border bg-surface p-4">
              <WindowChart
                cs={cs}
                code={w.code}
                from={w.from}
                to={w.to}
                dayTypes={/ramadan/i.test(w.dayWord) ? ["ramadan"] : ["closed", "saturday"]}
                dayWord={w.dayWord}
                tone={tone}
              />
            </section>
          ) : verified ? (
            <section aria-labelledby="before-after" className="flex flex-col gap-2">
              <h2 id="before-after" className="type-label-14 text-text">
                Metered use fell below what the Lecture Hall would have used without the fix
              </h2>
              <div className="rounded-(--radius-md) border border-border bg-surface p-4">
                <MvChart cs={cs} mv={cs.data.mv.I1} expected="Expected without the fix" />
              </div>
            </section>
          ) : null}
          <section className="max-w-(--measure)">
            <Disclosure summary="What the agent wrote">
              <AgentText cs={cs} text={finding.judgment.claim} className="mt-2" />
            </Disclosure>
          </section>
        </div>
      </div>
      <aside aria-label="Outcome" className="flex w-(--sheet-w) shrink-0 flex-col gap-4 border-l border-border bg-surface px-5 py-5 max-tablet:w-full max-tablet:border-t max-tablet:border-l-0">
        <div className="flex flex-col gap-1">
          <span className="type-copy-12 text-text-2">Outcome</span>
          <h2 className="type-heading-20 text-text">
            {verified ? (stopped ? `Saved this year, stopped on ${stopped.since}` : "Fixed, saving verified") : STANDING_WORD[standing]}
          </h2>
        </div>
        <ol className="flex flex-col">
          {steps.map((st, k) => (
            <li key={st.label} className="relative flex gap-3 pb-4">
              {k < steps.length - 1 ? <span aria-hidden className="absolute top-3 bottom-0 left-1 w-px bg-border" /> : null}
              <span aria-hidden className={cn("mt-1.5 size-2 shrink-0 rounded-(--radius-full)", k === steps.length - 1 ? "bg-text" : "bg-text-3")} />
              <div className="flex min-w-0 flex-col gap-0.5">
                <span className="type-label-13 text-text">{st.label}</span>
                <span className="type-copy-12 text-text-2 tabular">{st.date}</span>
                {st.note ? <span className="type-copy-12 text-text-2">{st.note}</span> : null}
              </div>
            </li>
          ))}
        </ol>
        <p className="type-copy-12 text-text-2">
          {standing === "fixed" && !verified
            ? "Who fixed it, and how, is not recorded. Barid saw the fault stop in the meter data."
            : verified
              ? "Barid keeps measuring it; the saving counts in Savings."
              : sample
                ? cs.data.annotations.dismissed.note
                : "It comes back to Needs you when the date passes, or when you reopen it on Today."}
        </p>
        <div className="flex flex-wrap gap-2">
          <Link
            to={`/audit?finding=${finding.id}`}
            className="inline-flex h-(--control) items-center rounded-(--radius-md) border border-border px-3 type-label-13 text-text-2 hover:bg-hover hover:text-text"
          >
            See it in Audit
          </Link>
          {verified ? (
            <Link
              to="/savings"
              className="inline-flex h-(--control) items-center rounded-(--radius-md) border border-border px-3 type-label-13 text-text-2 hover:bg-hover hover:text-text"
            >
              See it in Savings
            </Link>
          ) : null}
        </div>
      </aside>
    </div>
  );
}

function ReviewLoading() {
  return (
    <div className="flex min-h-0 flex-1 max-tablet:flex-col" role="status" aria-busy="true" aria-label="Loading the finding">
      <h1 className="sr-only">Loading the finding</h1>
      <div className="flex flex-1 flex-col gap-4 px-6 pt-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="w-1/2" />
        <Skeleton className="h-(--why-model-h) w-full" />
        <Skeleton className="h-52 w-full" />
      </div>
      <div className="flex w-(--sheet-w) flex-col gap-4 border-l border-border bg-surface p-5 max-tablet:w-full">
        <Skeleton className="w-2/3" />
        <Skeleton className="h-40 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    </div>
  );
}

export function Review() {
  return (
    <ErrorBoundary
      fallback={(e, retry) => (
        <EmptyState
          className="flex-1"
          icon={CircleAlert}
          title="Barid could not load this finding"
          level={1}
          body={`${e.message} Nothing was approved or changed. Try again.`}
          action={
            <Button variant="secondary" onClick={retry}>
              Try again
            </Button>
          }
        />
      )}
    >
      <Suspense fallback={<ReviewLoading />}>
        <ReviewReady />
      </Suspense>
    </ErrorBoundary>
  );
}
