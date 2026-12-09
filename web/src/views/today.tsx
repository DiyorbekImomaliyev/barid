import { ArrowDownWideNarrow, ArrowRight, CircleAlert, CircleCheck, Clock, Undo2 } from "lucide-react";
import { Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { useFlags } from "@/app/flags";
import { CopyStrip, OutdatedCopyBanner } from "@/components/copy-strip";
import { dismissCard, expectCard, memoryActions, withdrawCard } from "@/components/decide";
import { DismissDialog } from "@/components/dismiss-dialog";
import { ErrorBoundary } from "@/components/error-boundary";
import { StoreCard } from "@/components/finding-card";
import { CardHistory, MemoryPanel } from "@/components/memory-note";
import { memoryOf } from "@/data/fields/memory";
import { StaleBanner } from "@/components/stale-banner";
import { TourSlot } from "@/components/tour";
import { Button } from "@/components/ui/button";
import { MoreMenu } from "@/components/more-menu";
import { InfoMark } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { endedUndecided, isRunning, runningNew, reasonWord, storeTime, twinOf, useInbox, useScreenReady, type TodayItem } from "@/data/fields/today";
import type { CopyState } from "@/data/commands";
import { ScreenContext, useData } from "@/data/use-data";
import { cn } from "@/lib/cn";
import { dayYear, time } from "@/lib/format";
import type { Focus } from "@/scene/contract";
import { buildSite } from "@/scene/layout";
import { TwinView } from "@/scene/twin-view";
import { WorkOrderButton } from "@/components/work-order-button";
import { SITE } from "@/data/fields/bundle";
import { workOrderOf } from "@/data/contract";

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

/** The card's Review link: a verb. It is the primary action while the fault runs, a quiet one once it has ended. */
function ReviewLink({ card, running }: { card: string; running: boolean }) {
  return (
    <Link
      to={`/findings/${encodeURIComponent(card)}/review`}
      className={cn(
        "inline-flex h-(--control) items-center gap-2 rounded-(--radius-md) px-3 type-label-14 transition-colors duration-(--dur-1)",
        running ? "bg-accent-solid text-on-solid hover:bg-accent-solid-hover" : "border border-border-strong bg-surface text-text hover:bg-hover",
      )}
    >
      Review
    </Link>
  );
}

/** A section of the "All" list. It shows its first few; the rest open in place. */
function ListSection({ title, count, rows, limit = 3 }: { title: string; count: number; rows: ReactNode[]; limit?: number }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="flex flex-col gap-2">
      <h2 className="mt-2 flex h-8 items-center gap-2 type-label-14 text-text">
        {title} <span className="type-label-13 tabular text-text-3">{count}</span>
      </h2>
      <ul className="divide-y divide-border-subtle overflow-hidden rounded-(--radius-md) border border-border bg-surface">{open ? rows : rows.slice(0, limit)}</ul>
      {rows.length > limit ? (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => {
            setOpen((o) => !o);
          }}
          className="w-fit rounded-(--radius-md) px-2 py-1 type-label-13 text-text-2 hover:bg-hover hover:text-text"
        >
          {open ? "Show fewer" : `Show all ${String(rows.length)}`}
        </button>
      ) : null}
    </section>
  );
}

/**
 * A decided card as one row: what was decided, by whom and when; an approval can be undone until it applies. Two cards
 * with one title (the same fault on the same place at two times) are told apart by the day each began.
 */
function DecidedRow({ item, twin }: { item: TodayItem; twin?: boolean }) {
  const { card } = item;
  const d = card.decision;
  const at = storeTime(d?.at);
  const role = d ? d.role.replace(/-/g, " ") : "";
  const who = d ? `${role.charAt(0).toUpperCase()}${role.slice(1)}${at ? `, ${dayYear(at)} ${time(at)}` : ""}` : "";
  const what =
    card.state === "approved"
      ? `Approved · work order ${workOrderOf(card)}`
      : card.state === "dismissed"
        ? `Dismissed: ${reasonWord(d?.reason_code ?? null)}${d?.reason ? `, “${d.reason}”` : ""}`
        : card.state === "withdrawn"
          ? "Approval withdrawn, kept on record"
          : card.state === "suppressed"
            ? "Kept quiet by a note"
            : "Saving measured";
  return (
    <li className="flex flex-col gap-2 px-4 py-2.5">
      <div className="flex items-center gap-2.5">
        {card.state === "approved" ? (
          <Clock aria-hidden className="size-(--icon) shrink-0 text-text-2" />
        ) : (
          <CircleCheck aria-hidden className="size-(--icon) shrink-0 text-text-3" />
        )}
        <span className="flex min-w-0 flex-1 flex-col">
          <Link to={`/findings/${encodeURIComponent(card.id)}/review?from=all`} className="truncate type-label-14 text-text hover:underline">
            {card.title}
            {twin && storeTime(card.finding.first_seen) ? <span className="type-copy-12 tabular text-text-2"> · {dayYear(storeTime(card.finding.first_seen) ?? new Date())}</span> : null}
          </Link>
          <span className="truncate type-copy-12 text-text-2">
            {what}
            {who && card.state !== "withdrawn" ? ` · ${who}` : ""}
          </span>
        </span>
        {card.state === "approved" || card.state === "verified" ? <WorkOrderButton item={item} site={SITE} look="icon" /> : null}
        {card.state === "approved" ? (
          <Button
            variant="ghost"
            size="sm"
            icon={<Undo2 aria-hidden className="size-(--icon-sm)" />}
            onClick={() => {
              void withdrawCard(card);
            }}
          >
            Undo
          </Button>
        ) : null}
      </div>
      {card.state === "withdrawn" ? (
        <div className="pl-6.5">
          <CardHistory card={card} />
        </div>
      ) : null}
      {memoryOf(card) ? (
        <div className="pl-6.5">
          <MemoryPanel card={card} act={memoryActions(card)} />
        </div>
      ) : null}
    </li>
  );
}

/** The card frames, painted at once; after 2 s one line says what Barid is doing. */
function CardFrames({ copy }: { copy: CopyState }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSlow(true);
    }, 2_000);
    return () => {
      clearTimeout(timer);
    };
  }, []);
  return (
    <div role="status" aria-busy="true" aria-label="Loading the cards" className="flex flex-col gap-3">
      {[0, 1, 2].map((i) => (
        <div key={i} className="flex flex-col gap-3 rounded-(--radius-md) border border-border bg-surface p-4">
          <Skeleton className="w-3/5" />
          <Skeleton className="w-2/5" />
          <Skeleton className="w-4/5" />
          <Skeleton className="h-6 w-1/3" />
        </div>
      ))}
      {slow ? (
        <p className="type-copy-13 text-text-3">{copy.phase === "open" ? "Reading the cards from your copy" : "Opening your copy of the building graph"}</p>
      ) : null}
    </div>
  );
}

/** The campus in 3D, coloured by the cards that need someone; the hovered card's place lights. */
function CampusTwin({ items, hovered }: { items: readonly TodayItem[]; hovered: TodayItem | null }) {
  const { campus } = useData(["campus"]);
  const flags = useFlags();
  const navigate = useNavigate();
  const latest = useMemo(() => new Date(Math.max(0, ...items.map((i) => storeTime(i.card.finding.last_seen)?.getTime() ?? 0))), [items]);
  const twin = useMemo(() => twinOf(items.filter((i) => runningNew(i.card)), latest), [items, latest]);
  const site = useMemo(() => buildSite(campus, twin), [campus, twin]);
  const focus: Focus | null = hovered
    ? {
        id: hovered.card.id,
        status: hovered.card.value.basis === "none" ? "fault" : "waste",
        building: hovered.place?.building?.id ?? hovered.card.where.building ?? "",
        floors: hovered.place?.floors.map((f) => f.id) ?? [],
        zones: hovered.card.where.zones,
        ahus: hovered.place?.unit?.kind === "AHU" ? [hovered.place.unit.id] : [],
      }
    : null;
  const floors = twin.floorStatus.size;
  return (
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
      label={`QA-DOH Campus in 3D: ${String(floors)} floors with cards that need you.${hovered ? ` Showing: ${hovered.card.title}.` : ""}`}
    />
  );
}

function CampusCard({ items, hovered }: { items: readonly TodayItem[]; hovered: TodayItem | null }) {
  const frame = <Skeleton className="aspect-(--home-twin-aspect) w-full rounded-t-none" />;
  return (
    <Card
      title="Campus"
      action={
        <Link to="/explore" className="inline-flex items-center gap-1 type-label-13 text-text-2 hover:text-text">
          Explore
          <ArrowRight aria-hidden className="size-(--icon-sm)" />
        </Link>
      }
    >
      {/* The twin's read of the campus is not Today's figures: it never marks the screen ready. */}
      <ScreenContext value={false}>
        <ErrorBoundary fallback={() => <p className="p-4 type-copy-13 text-text-2">The 3D campus could not load. The cards are all on the left.</p>}>
          <Suspense fallback={frame}>
            <CampusTwin items={items} hovered={hovered} />
          </Suspense>
        </ErrorBoundary>
      </ScreenContext>
    </Card>
  );
}

function TodayScreen() {
  const { copy, inbox, retry } = useInbox();
  const [params, setParams] = useSearchParams();
  const all = params.get("list") === "all";
  const [hover, setHover] = useState<string | null>(null);
  const [dismissing, setDismissing] = useState<TodayItem | null>(null);
  useScreenReady(inbox.phase === "ready");

  const items = inbox.phase === "ready" ? inbox.value.items : [];
  const needs = items.filter((i) => runningNew(i.card));
  const ended = items.filter((i) => endedUndecided(i.card));
  const decided = items.filter((i) => i.card.state !== "new");
  const toApply = decided.filter((i) => i.card.state === "approved");
  const others = decided.filter((i) => i.card.state !== "approved");
  const titles = new Map<string, number>();
  for (const i of decided) titles.set(i.card.title, (titles.get(i.card.title) ?? 0) + 1);
  const row = (i: TodayItem) => <DecidedRow key={i.card.id} item={i} twin={(titles.get(i.card.title) ?? 0) > 1} />;
  const hovered = needs.find((i) => i.card.id === hover) ?? null;
  const card = (item: TodayItem, tour?: string) => (
    <StoreCard
      key={item.card.id}
      item={item}
      brief
      tour={tour}
      selected={hover === item.card.id}
      onHover={(h) => {
        setHover(h ? item.card.id : null);
      }}
      memory={<MemoryPanel card={item.card} act={memoryActions(item.card)} />}
      actions={
        <div className="flex items-center gap-1">
          <MoreMenu
            title={item.card.title}
            onDismiss={() => {
              setDismissing(item);
            }}
          />
          <ReviewLink card={item.card.id} running={isRunning(item.card)} />
        </div>
      }
    />
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-first-cards-ms={inbox.phase === "ready" ? Math.round(inbox.value.at) : undefined}>
      {inbox.phase === "ready" ? <StaleBanner asOf={new Date(performance.timeOrigin + inbox.value.at)} /> : null}
      <OutdatedCopyBanner copy={copy} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-(--content-max) flex-col gap-5 px-6 pt-5 pb-10 max-tablet:px-4">
          <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <h1 className="type-heading-24 text-text">Today</h1>
            <CopyStrip copy={copy} />
          </header>
          <TourSlot name="start" />

          <div className="grid grid-cols-12 gap-4 max-tablet:grid-cols-1">
            <div className="col-span-7 flex flex-col gap-3 max-tablet:col-span-full">
              <div className="flex h-(--control-sm) items-center justify-between">
                <h2 className="sr-only">{all ? "All cards" : "Needs you"}</h2>
                <Segmented
                  label="Which cards"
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
                          Needs you <span className="type-label-12 tabular text-text-2">{inbox.phase === "ready" ? needs.length : "–"}</span>
                        </>
                      ),
                    },
                    {
                      value: "all",
                      label: (
                        <>
                          All <span className="type-label-12 tabular text-text-2">{inbox.phase === "ready" ? items.length : "–"}</span>
                        </>
                      ),
                    },
                  ]}
                />
                <span className="flex items-center gap-1 type-copy-12 text-text-2">
                  <ArrowDownWideNarrow aria-hidden className="size-(--icon-sm)" />
                  By severity
                  <InfoMark label="How the list is ordered">
                    Barid&rsquo;s rank: severity, then electricity, then the newest. The colour is the kind, not the rank: red, a fault with no saving to
                    estimate; amber, cooling wasted.
                  </InfoMark>
                </span>
              </div>

              {inbox.phase === "loading" ? (
                <CardFrames copy={copy} />
              ) : inbox.phase === "error" ? (
                <div className="rounded-(--radius-md) border border-border bg-surface">
                  <EmptyState
                    icon={CircleAlert}
                    title="Barid could not load today's cards"
                    alert
                    body={`${inbox.error.message} Nothing was changed in the building.`}
                    action={
                      <Button variant="secondary" onClick={retry}>
                        Try again
                      </Button>
                    }
                  />
                </div>
              ) : needs.length || (all && ended.length) ? (
                <>
                  {needs.map((item, i) => card(item, i === 0 ? "needs" : undefined))}
                  {all && ended.length ? (
                    <h2 className="mt-2 flex h-8 items-center gap-2 type-label-14 text-text-2">
                      Ended <span className="type-label-13 tabular text-text-3">{ended.length}</span>
                    </h2>
                  ) : null}
                  {all ? ended.map((item) => card(item)) : null}
                </>
              ) : (
                <div className="rounded-(--radius-md) border border-border bg-surface">
                  <EmptyState
                    icon={CircleCheck}
                    title="Nothing is running that needs you"
                    body={items.length ? "Faults that have ended are under All." : "Barid found nothing on your copy."}
                    action={
                      items.length ? (
                        <Button
                          variant="secondary"
                          onClick={() => {
                            setParams(new URLSearchParams({ list: "all" }), { replace: true });
                          }}
                        >
                          See all
                        </Button>
                      ) : undefined
                    }
                  />
                </div>
              )}

              {toApply.length ? <ListSection title="To apply" count={toApply.length} rows={toApply.map(row)} /> : null}
              {all && others.length ? <ListSection title="Decided" count={others.length} rows={others.map(row)} /> : null}
            </div>

            <div className="sticky top-0 col-span-5 flex flex-col gap-4 self-start max-tablet:static max-tablet:col-span-full">
              <CampusCard items={items} hovered={hovered} />
            </div>
          </div>
        </div>
      </div>
      {dismissing ? (
        <DismissDialog
          card={dismissing.card}
          open
          onOpenChange={(o) => {
            if (!o) setDismissing(null);
          }}
          onDismiss={(code, note) => dismissCard(dismissing.card, code, note, reasonWord(code))}
          onExpect={(fields) => expectCard(dismissing.card, fields)}
        />
      ) : null}
    </div>
  );
}

/** Today: the findings that need the person, read from their copy of the graph. */
export function Today() {
  return (
    <ErrorBoundary
      fallback={(error, retry) => (
        <EmptyState
          className="flex-1"
          icon={CircleAlert}
          title="Barid could not load today's cards"
          level={1}
          body={`${error.message} Nothing was changed in the building.`}
          action={
            <Button variant="secondary" onClick={retry}>
              Try again
            </Button>
          }
        />
      )}
    >
      <TodayScreen />
    </ErrorBoundary>
  );
}

