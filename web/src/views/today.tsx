import { ArrowDownWideNarrow, ArrowRight, CircleAlert, CircleCheck, Clock, EyeOff, Fan, MoreHorizontal, Undo2 } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { Suspense, useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { useFlags } from "@/app/flags";
import { DismissDialog } from "@/components/dismiss-dialog";
import { ErrorBoundary } from "@/components/error-boundary";
import { Fact } from "@/components/fact";
import { FindingCard, ReviewButton } from "@/components/finding-card";
import { StatusIcon } from "@/components/status";
import { Term } from "@/components/term";
import { Button } from "@/components/ui/button";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { toast } from "@/components/ui/toast-store";
import { InfoMark } from "@/components/ui/popover";
import { Tooltip } from "@/components/ui/tooltip";
import { useCampus, type CampusState } from "@/data/campus";
import { decide, undo, useDecisions } from "@/data/decisions";
import type { Finding } from "@/data/model";
import { cn } from "@/lib/cn";
import { day, dayTime, time } from "@/lib/format";
import { tokenNumber } from "@/lib/tokens";
import { appliesOn, onDay } from "@/data/applies";
import { currentRole, roleOf } from "@/data/prefs";
import { registerOf } from "@/data/register";
import { RegisterRowItem } from "@/components/register-row";
import { CampusDay } from "@/components/campus-day";
import { Segmented } from "@/components/ui/segmented";
import { localDay, useNow } from "@/data/time";
import type { Focus } from "@/scene/contract";
import { buildSite } from "@/scene/layout";
import { TwinView } from "@/scene/twin-view";
import { StaleBanner } from "@/components/stale-banner";

function Card({ title, action, children, className }: { title: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn("flex flex-col rounded-(--radius-md) border border-border bg-surface", className)}>
      <header className="flex h-10 shrink-0 items-center justify-between border-b border-border-subtle px-4">
        <h2 className="type-label-14 text-text">{title}</h2>
        {action}
      </header>
      {children}
    </section>
  );
}

interface Change {
  at: string;
  icon: ReactNode;
  text: ReactNode;
}

/** Since 08:00 yesterday, as short event rows. Every number is a fact with the same baseline as the cards. */
function overnight(cs: CampusState): Change[] {
  const { data, asOf, facts, names } = cs;
  const since = asOf.getTime() - 24 * 3_600_000;
  const out: Change[] = [];
  const start = new Date(data.series.start).getTime();
  // Air units that started in the last day, grouped by the hour they started (one row per hour).
  const starts = new Map<number, string[]>();
  for (const ahu of ["LH-AHU-1", "LH-AHU-2"]) {
    const fan = data.series.streams[`${ahu}.FAN_STATUS`] ?? [];
    for (let i = Math.round((since - start) / 3_600_000) + 1; i <= Math.round((asOf.getTime() - start) / 3_600_000); i++) {
      if ((fan[i] ?? 0) > 0.5 && (fan[i - 1] ?? 0) <= 0.5) starts.set(i, [...(starts.get(i) ?? []), ahu]);
    }
  }
  for (const [i, ahus] of starts) {
    const named = ahus.map((a) => names.ahu(a));
    const word =
      named.length > 1
        ? `${named
            .slice(0, -1)
            .join(", ")
            .replace(/ (\d+)$/, "s $1")} and ${(named.at(-1) ?? "").replace(/^\D+/, "")}`
        : (named[0] ?? "");
    out.push({
      at: time(new Date(start + i * 3_600_000)),
      icon: <Fan aria-hidden className="size-(--icon-sm) text-text-2" />,
      text: (
        <>
          <Tooltip label={`${ahus.join(", ")}: started on a break day, with no classes today`}>
            <span tabIndex={0} className="text-text">
              {word}
            </span>
          </Tooltip>{" "}
          started
        </>
      ),
    });
  }
  // Only what happened. A quiet night adds no row; new findings appear in the list, not here.
  out.unshift({
    at: "Yesterday",
    icon: <StatusIcon status="waste" size="sm" />,
    text: (
      <span>
        Lecture Hall cooling used <Fact f={facts.lh.yesterdayElec} className="text-text" />
        &nbsp;kWh of electricity, <Fact f={facts.lh.yesterdayExtraElec} /> more than a{" "}
        <Term k="closed day" className="text-text-2">
          closed day
        </Term>
      </span>
    ),
  });
  return out;
}

/** One main action per card; Dismiss sits in the standard "more" menu beside it. */
function MoreMenu({ title, onDismiss }: { title: string; onDismiss: () => void }) {
  return (
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger
        aria-label={`More actions: ${title}`}
        className="inline-flex size-(--control) items-center justify-center rounded-(--radius-md) text-text-2 hover:bg-hover hover:text-text data-[state=open]:bg-overlay"
      >
        <MoreHorizontal aria-hidden className="size-(--icon)" />
      </DropdownMenu.Trigger>
      <DropdownMenu.Content
        align="end"
        sideOffset={tokenNumber("space-unit")}
        className="z-(--z-popover) min-w-40 rounded-(--radius-md) border border-border bg-raised p-1 shadow-e2"
      >
        <DropdownMenu.Item
          onSelect={onDismiss}
          className="flex h-(--control) cursor-default items-center gap-2 rounded-(--radius-sm) px-2 type-copy-13 text-text outline-none select-none data-[highlighted]:bg-hover"
        >
          <EyeOff aria-hidden className="size-(--icon-sm) text-text-2" />
          Dismiss…
        </DropdownMenu.Item>
      </DropdownMenu.Content>
    </DropdownMenu.Root>
  );
}

/** The calendar word for a day: term, a named break, or closed. */
function dayWord(cs: CampusState, t: number): string {
  const d = localDay(t);
  const type = cs.data.daily.find((x) => x.meter === "LH-M-CHW" && x.day === d)?.day_type;
  return type === "term" ? "Term day" : type === "break" ? "Winter break" : "Campus closed";
}

/**
 * The title and the day, nothing else. Counts that the list below could not explain ("15 alarms",
 * "5 groups too cold") left, and the year's saving moved to Savings, its home: Today is the work, not the result.
 */
function Header({ cs }: { cs: CampusState }) {
  const now = useNow(cs.data);
  return (
    <header className="flex items-baseline gap-3">
      <h1 className="type-heading-24 text-text">Today</h1>
      {now.latest ? (
        <span className="type-copy-14 text-text-2">{dayWord(cs, cs.asOf.getTime() - 1)}</span>
      ) : (
        // The app time was moved on Explore; the findings do not move with it.
        <span className="flex items-center gap-1.5 type-copy-14 text-text-2">
          <span className="inline-flex h-5 items-center gap-1 rounded-(--radius-full) bg-accent-subtle px-2 type-label-12 text-accent">Replay</span>
          {dayTime(now.t)}
          <InfoMark label="What a replay changes">
            The findings on this page stand on the latest data, {time(cs.asOf)} {day(cs.asOf)}. Only Explore&rsquo;s readings follow the replayed time. The top
            bar takes you back to the latest hour.
          </InfoMark>
        </span>
      )}
    </header>
  );
}

/** A finding the person approved this session: approved is not applied, so the icon is a neutral clock. */
function ApprovedRow({ cs, finding, at }: { cs: CampusState; finding: Finding; at: Date }) {
  const on = appliesOn(cs, finding);
  return (
    <li className="flex items-center gap-2.5 px-4 py-2.5">
      <Clock aria-hidden className="size-(--icon) shrink-0 text-text-2" />
      <Link to={`/findings/${finding.id}/review`} className="min-w-0 flex-1 truncate type-label-14 text-text hover:underline">
        {finding.title}
      </Link>
      <span className="type-copy-12 whitespace-nowrap text-text-2 tabular">
        approved {time(at)} · {on ? `applies ${onDay(on)}` : "waits for the site team"}
      </span>
      <InfoMark label="What happens next">
        A work order is open for the site team. Once the change applies, Barid measures the saving against the same days without it.
      </InfoMark>
      <Button
        variant="ghost"
        size="sm"
        icon={<Undo2 aria-hidden className="size-(--icon-sm)" />}
        onClick={() => {
          undo(finding.id);
          toast("Approval undone. Nothing was changed in the building.");
        }}
      >
        Undo
      </Button>
    </li>
  );
}

/** A section of Today's "All" list. It shows its first few; the rest open in place. */
function ListSection({
  title,
  count,
  info,
  rows,
  limit = 3,
  moreLabel,
  right,
}: {
  title: string;
  count: number;
  info?: ReactNode;
  rows: ReactNode[];
  limit?: number;
  moreLabel?: string | undefined;
  right?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const shown = open ? rows : rows.slice(0, limit);
  return (
    <section className="flex flex-col gap-2">
      <h2 className="mt-2 flex h-8 items-center gap-2 type-label-14 text-text">
        {title} <span className="type-label-13 tabular text-text-3">{count}</span>
        {info}
        {right ? <span className="ml-auto">{right}</span> : null}
      </h2>
      <ul className="overflow-hidden rounded-(--radius-md) border border-border bg-surface">{shown}</ul>
      {rows.length > limit ? (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => {
            setOpen((o) => !o);
          }}
          className="w-fit rounded-(--radius-md) px-2 py-1 type-label-13 text-text-2 hover:bg-hover hover:text-text"
        >
          {open ? "Show fewer" : (moreLabel ?? `Show all ${String(rows.length)}`)}
        </button>
      ) : null}
    </section>
  );
}

function TodayReady() {
  const cs = useCampus();
  const { data } = cs;
  const flags = useFlags();
  const navigate = useNavigate();
  const empty = cs.findings.length === 0;
  const allDecisions = useDecisions();
  const now = useNow(data);
  // In a replay, a decision made after the replayed time has not happened yet.
  const decisions = now.latest ? allDecisions : new Map([...allDecisions].filter(([, d]) => d.at.getTime() <= now.t.getTime()));
  const [hover, setHover] = useState<string | null>(null);
  // Today holds every finding. "Needs you" by default; "All" adds what is applying, dismissed and fixed.
  const [params, setParams] = useSearchParams();
  const all = params.get("list") === "all";
  const [dismissing, setDismissing] = useState<Finding | null>(null);
  // Reopen moves the sample dismissed finding into Needs you at once.
  const [reopened, setReopened] = useState(false);
  const sampleDismissed = cs.findings.find((f) => f.group === "dismissed");
  const site = useMemo(() => buildSite(data.campus, cs.twin), [data, cs.twin]);
  const needs = [...cs.needs, ...(reopened && sampleDismissed ? [sampleDismissed] : [])].filter((f) => !decisions.has(f.id));
  const approved = cs.needs.filter((f) => decisions.get(f.id)?.kind === "approved");
  const register = registerOf(cs, decisions);
  const dismissedRows = register.filter((r) => r.standing === "dismissed" && !(r.sample && reopened));
  const fixedRows = register.filter((r) => r.standing === "fixed");
  const year = cs.asOf.getFullYear();
  const fixedThisYear = fixedRows.filter((r) => r.date?.getFullYear() === year);
  const fixedBefore = fixedRows.filter((r) => r.date?.getFullYear() !== year);
  const allCount = needs.length + approved.length + dismissedRows.length + fixedRows.length;
  const changes = useMemo(() => (empty ? [] : overnight(cs)), [cs, empty]);
  const hovered = needs.find((f) => f.id === hover) ?? null;
  const focus: Focus | null = hovered
    ? {
        id: hovered.id,
        status: hovered.status,
        building: hovered.building,
        floors: hovered.floors,
        zones: hovered.zones,
        ahus: [...new Set(data.campus.zones.filter((z) => hovered.zones.includes(z.id)).map((z) => z.ahu ?? ""))].filter(Boolean),
      }
    : null;
  const wastingFloors = [...cs.twin.floorStatus.values()].filter((s) => s === "waste").length;
  const faultFloors = [...cs.twin.floorStatus.values()].filter((s) => s === "fault").length;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <StaleBanner asOf={cs.asOf} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-(--content-max) flex-col gap-5 px-6 pt-5 pb-10 max-tablet:px-4">
          <Header cs={cs} />

          <div className="grid grid-cols-12 gap-4 max-tablet:grid-cols-1">
            <div className="col-span-7 flex flex-col gap-3 max-tablet:col-span-full">
              <div className="flex h-(--control-sm) items-center justify-between">
                <h2 className="sr-only">{all ? "All findings" : "Needs you"}</h2>
                <Segmented
                  label="Which findings"
                  value={all ? "all" : "needs"}
                  onChange={(v) => {
                    const n = new URLSearchParams(params);
                    if (v === "all") n.set("list", "all");
                    else n.delete("list");
                    setParams(n, { replace: true });
                  }}
                  items={[
                    {
                      value: "needs",
                      label: (
                        <>
                          Needs you <span className="type-label-12 tabular text-text-2">{needs.length}</span>
                        </>
                      ),
                    },
                    {
                      value: "all",
                      label: (
                        <>
                          All <span className="type-label-12 tabular text-text-2">{allCount}</span>
                        </>
                      ),
                    },
                  ]}
                />
                <span className="flex items-center gap-3">
                  <span className="flex items-center gap-1 type-copy-12 text-text-2">
                    <ArrowDownWideNarrow aria-hidden className="size-(--icon-sm)" />
                    Largest first
                    <InfoMark label="How the list is ordered">By electricity a year, largest first.</InfoMark>
                  </span>
                </span>
              </div>
              {needs.length ? (
                needs.map((f, i) => (
                  <FindingCard
                    key={f.id}
                    tour={i === 0 ? "needs" : undefined}
                    finding={f}
                    cs={cs}
                    variant="list"
                    selected={hover === f.id}
                    onHover={(h) => {
                      setHover(h ? f.id : null);
                    }}
                    notes={
                      f.group === "dismissed" ? (
                        <p className="flex items-center gap-1.5 type-copy-12 text-text-2">
                          <span className="inline-flex h-5 items-center rounded-(--radius-full) bg-accent-subtle px-2 type-label-12 text-accent">Reopened</span>
                          was dismissed by the {cs.data.annotations.dismissed.by.toLowerCase()}
                        </p>
                      ) : undefined
                    }
                    actions={
                      <div className="flex items-center gap-1">
                        <MoreMenu
                          title={f.title}
                          onDismiss={() => {
                            setDismissing(f);
                          }}
                        />
                        {f.group === "dismissed" ? <span className="type-copy-12 text-text-2">No fix yet</span> : <ReviewButton id={f.id} />}
                      </div>
                    }
                  />
                ))
              ) : (
                <div className="rounded-(--radius-md) border border-border bg-surface">
                  <EmptyState
                    icon={CircleCheck}
                    title="Nothing needs you this morning"
                    body={`Barid checked ${String(data.campus.zones.length)} room groups, ${String(data.campus.ahus.length)} air units and ${String(data.campus.ets.length)} cooling stations. All ran only when rooms were booked.`}
                    action={<Button variant="secondary">See last month</Button>}
                  />
                </div>
              )}

              {approved.length ? (
                <>
                  <h2 className="mt-2 flex h-8 items-center gap-2 type-label-14 text-text">
                    To apply <span className="type-label-13 tabular text-text-3">{approved.length}</span>
                  </h2>
                  <ul className="divide-y divide-border-subtle overflow-hidden rounded-(--radius-md) border border-border bg-surface">
                    {approved.map((f) => (
                      <ApprovedRow key={f.id} cs={cs} finding={f} at={decisions.get(f.id)?.at ?? cs.asOf} />
                    ))}
                  </ul>
                </>
              ) : null}

              {all && !empty && dismissedRows.length ? (
                <ListSection
                  title="Dismissed"
                  count={dismissedRows.length}
                  rows={dismissedRows.map((r, i) => {
                    const d = decisions.get(r.finding.id);
                    const h = r.sample
                      ? cs.data.annotations.dismissed
                      : { by: roleOf(d?.by ?? currentRole()).name, at: d ? time(d.at) : "", reason: d?.reason ?? "", until: d?.until ?? "" };
                    return (
                      <RegisterRowItem
                        key={r.finding.id}
                        row={r}
                        first={i === 0}
                        detail={
                          <span className="type-copy-12 text-pretty text-text-2">
                            {h.by} · <span className="text-text">{h.reason}</span> · until <span className="tabular">{h.until}</span>
                          </span>
                        }
                        end={
                          <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => {
                              if (r.sample) {
                                setReopened(true);
                                toast("Reopened. It is back in Needs you.", () => {
                                  setReopened(false);
                                });
                              } else {
                                undo(r.finding.id);
                                toast("Reopened. It is back in Needs you.");
                              }
                            }}
                          >
                            Reopen
                          </Button>
                        }
                      />
                    );
                  })}
                />
              ) : null}

              {/* The fixed half was Savings again; it folds into one line that leads there. */}
              {all && !empty && fixedRows.length ? (
                <p className="flex items-center gap-2 px-1 type-copy-13 text-text-2">
                  <CircleCheck aria-hidden className="size-(--icon-sm) text-text-3" />
                  <span>
                    <span className="tabular">{fixedThisYear.length}</span> fixed this year
                    {fixedBefore.length ? (
                      <>
                        , <span className="tabular">{fixedBefore.length}</span> before
                      </>
                    ) : null}
                    . Their savings and records are in{" "}
                    <Link to="/savings" className="text-accent underline underline-offset-2">
                      Savings
                    </Link>
                    .
                  </span>
                </p>
              ) : null}

              {/* The overnight events sit under the work, the campus takes the side. */}
              <Card title="Since yesterday">
                {changes.length ? (
                  <ol className="flex flex-col px-4 py-1.5">
                    {changes.map((c, i) => (
                      <li key={i} className={cn("flex items-center gap-3 py-2", i > 0 && "border-t border-border-subtle")}>
                        <span className="w-16 shrink-0 type-copy-12 tabular text-text-2">{c.at}</span>
                        {c.icon}
                        <span className="min-w-0 type-copy-13 text-text-2">{c.text}</span>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="p-4 type-copy-13 text-text-2">Nothing changed overnight.</p>
                )}
              </Card>
            </div>

            <div className="sticky top-0 col-span-5 flex flex-col gap-4 self-start max-tablet:static max-tablet:col-span-full">
              <Card
                title="Campus"
                action={
                  <Link to="/explore" className="inline-flex items-center gap-1 type-label-13 text-text-2 hover:text-text">
                    Explore
                    <ArrowRight aria-hidden className="size-(--icon-sm)" />
                  </Link>
                }
              >
                <TwinView
                  // The card's height follows the campus's shape from Explore's side, so no empty band sits above or below it.
                  className="aspect-(--home-twin-aspect) w-full rounded-b-(--radius-md)"
                  site={site}
                  selection={{ building: null, floor: null }}
                  focus={focus}
                  camera={flags.camera}
                  level="site"
                  chrome={false}
                  onSelect={(floor, building) => {
                    void navigate(floor ? `/explore?floor=${floor}` : building ? `/explore?floor=none&building=${building}` : "/explore?level=site");
                  }}
                  label={`QA-DOH Campus in 3D: ${String(wastingFloors + faultFloors)} floors with open findings.${hovered ? ` Showing: ${hovered.title}.` : ""}`}
                >
                  {/* The last 24 hours on the campus, in place of the "floors wasting" chip (it says the same at rest). */}
                  <CampusDay findings={needs} />
                </TwinView>
              </Card>
            </div>
          </div>
        </div>
      </div>
      {dismissing ? (
        <DismissDialog
          finding={dismissing}
          open
          onOpenChange={(o) => {
            if (!o) setDismissing(null);
          }}
          onConfirm={(reason, until) => {
            const f = dismissing;
            decide(f.id, { kind: "dismissed", at: new Date(), reason, until });
            setDismissing(null);
            toast(`Dismissed until ${until}. Reason saved: ${reason}.`, () => {
              undo(f.id);
            });
          }}
        />
      ) : null}
    </div>
  );
}

function TodayLoading() {
  return (
    <div className="min-h-0 flex-1 overflow-hidden" role="status" aria-busy="true" aria-label="Loading today">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-4 px-6 pt-5 max-tablet:px-4">
        <h1 className="type-heading-20 text-text">Today</h1>
        <Skeleton className="h-11 w-full" />
        <div className="grid grid-cols-12 gap-4 max-tablet:grid-cols-1">
          <div className="col-span-7 flex flex-col gap-3 max-tablet:col-span-full">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex flex-col gap-3 rounded-(--radius-md) border border-border bg-surface p-4">
                <Skeleton className="w-3/5" />
                <Skeleton className="w-2/5" />
                <Skeleton className="w-4/5" />
                <Skeleton className="h-6 w-1/3" />
              </div>
            ))}
            <p className="type-copy-13 text-text-3">Running 3 of 5 queries</p>
          </div>
          <div className="col-span-5 flex flex-col gap-4 max-tablet:col-span-full">
            <Skeleton className="h-(--home-twin-h-tall) w-full" />
            <Skeleton className="h-40 w-full" />
          </div>
        </div>
      </div>
    </div>
  );
}

function TodayError({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <EmptyState
      className="flex-1"
      icon={CircleAlert}
      title="Barid could not load today's findings"
      level={1}
      body={`${error.message} Nothing was changed in the building, and Barid has no earlier copy on this device.`}
      action={
        <Button variant="secondary" onClick={retry}>
          Try again
        </Button>
      }
    />
  );
}

export function Today() {
  return (
    <ErrorBoundary fallback={(e, retry) => <TodayError error={e} retry={retry} />}>
      <Suspense fallback={<TodayLoading />}>
        <TodayReady />
      </Suspense>
    </ErrorBoundary>
  );
}
