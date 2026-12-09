import { ArrowLeft, Check, ChevronDown, ChevronUp, CircleAlert, Clock, Undo2 } from "lucide-react";
import { Tabs } from "radix-ui";
import { Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { useFlags } from "@/app/flags";
import { CopyStrip, OutdatedCopyBanner } from "@/components/copy-strip";
import { approveCard, dismissCard, expectCard, memoryActions, withdrawCard } from "@/components/decide";
import { CardHistory, MemoryPanel } from "@/components/memory-note";
import { approvalUndone, memoryOf } from "@/data/fields/memory";
import { DismissDialog } from "@/components/dismiss-dialog";
import { ErrorBoundary } from "@/components/error-boundary";
import { EvidencePath, ShowWhy } from "@/components/evidence-path";
import { FaultMark, GraphChangeBlock, Standing, StoreFigure, StorePlace } from "@/components/finding-card";
import { GraphHelped } from "@/components/graph-helped";
import { MeasuredPanel } from "@/components/measured-result";
import { TwinPreview } from "@/components/twin-preview";
import { repairOf, usePreview } from "@/components/twin-preview-read";
import { PlayCaption } from "@/components/play-caption";
import { StoreQueryChip } from "@/components/query-chip";
import { StaleBanner } from "@/components/stale-banner";
import { useTourState } from "@/components/tour-store";
import { usePlay } from "@/components/use-play";
import { WorkOrderButton } from "@/components/work-order-button";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { Disclosure, InfoMark } from "@/components/ui/popover";
import { EmptyState, Skeleton } from "@/components/ui/states";
import type { CopyState } from "@/data/commands";
import type { CardEvidence, InboxCard } from "@/data/contract";
import {
  effectLines,
  figureOf,
  isRunning,
  isWatched,
  runningNew,
  reasonWord,
  statusOf,
  storeTime,
  twinOf,
  useCardDetail,
  useInbox,
  useProofs,
  useScreenReady,
  useStatements,
  type CardDetail,
  type PathStep,
  type TodayItem,
} from "@/data/fields/today";
import { SCREEN_READS } from "@/data/fields/registry";
import { hopsOf } from "@/data/fields/today-path";
import { SITE } from "@/data/fields/bundle";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";
import { ScreenContext, useData } from "@/data/use-data";
import { cn } from "@/lib/cn";
import { dayYear, time } from "@/lib/format";
import { tokenNumber } from "@/lib/tokens";
import type { Focus } from "@/scene/contract";
import { buildSite } from "@/scene/layout";
import { TwinView } from "@/scene/twin-view";
import { workOrderOf } from "@/data/contract";

const FACT_LABEL: Readonly<Record<CardEvidence["fact"], string>> = {
  finding: "The finding",
  reason: "The reasoning",
  value: "The figure",
};

/** A card's Review; a hotel card's carries the site, since findings belong to the campus unless told otherwise. */
const reviewPath = (card: string, all: boolean, hotel = false) =>
  `/findings/${encodeURIComponent(card)}/review${all ? "?from=all" : hotel ? "?site=hotel" : ""}`;

/** Where Review was opened from, and the copy it reads: Today on the campus, Tonight on the hotel. */
function useReviewSite(): {
  hotel: boolean;
  store: string;
  home: { to: string; label: string };
} {
  const hotel = useSite() === "hotel";
  return hotel ? { hotel, store: HOTEL_SITE, home: { to: "/tonight", label: "Tonight" } } : { hotel, store: SITE, home: { to: "/today", label: "Today" } };
}

// ---------------------------------------------------------------- pieces

type StepState = "done" | "current" | "next";

function Step({ n, label, date, state }: { n: number; label: string; date?: string | undefined; state: StepState }) {
  return (
    <span className="flex items-center gap-1.5" aria-current={state === "current" ? "step" : undefined}>
      <span
        className={cn(
          "inline-flex size-5 items-center justify-center rounded-(--radius-full) type-label-12 tabular",
          state === "done" ? "bg-overlay text-text" : state === "current" ? "bg-accent-solid text-on-solid" : "border border-border text-text-3",
        )}
      >
        {state === "done" ? <Check aria-hidden className="size-(--icon-sm)" /> : <span className="sr-only">{n}</span>}
      </span>
      <span className={cn("type-label-13 whitespace-nowrap", state === "next" ? "text-text-3" : "text-text")}>{label}</span>
      {date ? <span className="type-copy-12 whitespace-nowrap tabular text-text-2">{date}</span> : null}
    </span>
  );
}

/** Where the card is, from its state on the copy: found, decided, applied, measured. */
function Lifecycle({ card }: { card: InboxCard }) {
  const first = storeTime(card.finding.first_seen);
  const at = storeTime(card.decision?.at);
  // The day it was found is on the header's "Running since" line; the step names it in its tooltip.
  const found = {
    label: "Found",
    title: first ? dayYear(first) : undefined,
    state: "done" as StepState,
  };
  const steps: {
    label: string;
    date?: string | undefined;
    title?: string | undefined;
    state: StepState;
  }[] =
    card.state === "approved"
      ? [
          found,
          {
            label: "Approved",
            date: at ? dayYear(at) : undefined,
            state: "current",
          },
          { label: "Applied", state: "next" },
          { label: "Measured", state: "next" },
        ]
      : card.state === "verified"
        ? [found, { label: "Approved", state: "done" }, { label: "Applied", state: "done" }, { label: "Measured", state: "current" }]
        : card.state === "dismissed"
          ? [
              found,
              {
                label: "Dismissed",
                date: at ? dayYear(at) : undefined,
                state: "current",
              },
            ]
          : card.state === "withdrawn"
            ? [
                found,
                { label: "Approved", state: "done" },
                {
                  label: "Withdrawn",
                  date: at ? dayYear(at) : undefined,
                  state: "current",
                },
              ]
            : [found, { label: "Review", state: "current" }, { label: "Applied", state: "next" }, { label: "Measured", state: "next" }];
  return (
    <ol aria-label="Progress" className="flex items-center gap-1.5 max-tablet:flex-wrap max-tablet:gap-y-1">
      {steps.map((s, i) => (
        <li key={s.label} className="flex items-center gap-1.5" title={s.title}>
          {i > 0 ? <span aria-hidden className="h-px w-4 bg-border" /> : null}
          <Step n={i + 1} label={s.label} date={s.date} state={s.state} />
        </li>
      ))}
    </ol>
  );
}

function BackLink({ to, label }: { to: string; label: string }) {
  return (
    <Link
      to={to}
      className="inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) pr-2 pl-1 type-label-13 text-text-2 hover:bg-hover hover:text-text"
    >
      <ArrowLeft aria-hidden className="size-(--icon)" />
      {label}
    </Link>
  );
}

function SheetSection({ children }: { children: ReactNode }) {
  return <section className="flex flex-col gap-2 px-5 py-4">{children}</section>;
}

/** The model with the path drawn on it; the step being played or hovered lights. */
function WhyModel({
  items,
  item,
  steps,
  play,
  hover,
}: {
  items: readonly TodayItem[];
  item: TodayItem;
  steps: readonly PathStep[];
  play: ReturnType<typeof usePlay>;
  hover: number | null;
}) {
  const { campus } = useData(["campus"]);
  const flags = useFlags();
  const tour = useTourState();
  const { card, place } = item;
  const latest = useMemo(() => new Date(Math.max(0, ...items.map((i) => storeTime(i.card.finding.last_seen)?.getTime() ?? 0))), [items]);
  const site = useMemo(
    () =>
      buildSite(
        campus,
        twinOf(
          items.filter((i) => runningNew(i.card)),
          latest,
        ),
      ),
    [campus, items, latest],
  );
  const hops = useMemo(() => hopsOf(steps, item), [steps, item]);
  const building = place?.building?.id ?? card.where.building ?? "";
  const ahus = steps.filter((s) => s.kind === "AHU").flatMap((s) => s.ids);
  const focus: Focus = {
    id: card.id,
    status: statusOf(card),
    building,
    floors: place?.floors.map((f) => f.id) ?? [],
    zones: card.where.zones,
    ahus,
  };
  return (
    <TwinView
      className="h-full min-h-(--why-model-h)"
      site={site}
      selection={{ building, floor: null }}
      camera={flags.camera}
      level="building"
      mode="path"
      focus={focus}
      hops={hops}
      activeHop={play.active}
      hoverHop={hover}
      followHop={play.active !== null}
      // The compact play caption sits top left: frame each step below it. While tour step 3 sits on the model, frame below it.
      insets={{
        top:
          play.active !== null
            ? tokenNumber("control-sm") + tokenNumber("space-unit") * 8
            : tour.path === "why" && tour.step === 0
              ? tokenNumber("space-unit") * 44
              : 0,
        right: 0,
        bottom: 0,
        left: 0,
      }}
      chrome={false}
      label={`${place?.building?.name ?? building} with its floors separated. The path runs from the cooling plant to ${String(card.where.zones.length)} room groups.`}
    >
      {play.active !== null ? <PlayCaption hops={hops} play={play} compact /> : null}
    </TwinView>
  );
}

/**
 * "Why": the model beside the numbered path; "Show why" plays it and opens the query, its rows and its time. The
 * model is the campus's 3D; a hotel card shows the path alone.
 */
function Why({
  items,
  item,
  detail,
  store,
  model = true,
}: {
  items: readonly TodayItem[];
  item: TodayItem;
  detail: CardDetail;
  store: string;
  model?: boolean;
}) {
  const statements = useStatements();
  const play = usePlay(detail.path.length);
  const [hover, setHover] = useState<number | null>(null);
  // `?why=1` (the tour's "see why") lands with the path open and playing.
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState(params.get("why") === "1");
  const startPlay = play.start;
  useEffect(() => {
    if (params.get("why") !== "1") return;
    startPlay();
    const n = new URLSearchParams(params);
    n.delete("why");
    setParams(n, { replace: true });
  }, [params, setParams, startPlay]);
  const statement = statements.phase === "ready" ? statements.value.get(SCREEN_READS.path.query)?.statement : undefined;
  const frame = <Skeleton className="h-full min-h-(--why-model-h) w-full rounded-none" />;
  return (
    <section aria-labelledby="why" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h2 id="why" className="flex items-center gap-1.5 type-label-14 text-text">
          From the plant to the rooms
          <InfoMark label="About this view">Schematic, not to scale. Hover or focus a step to find it in the model.</InfoMark>
        </h2>
        <span className="flex flex-wrap items-center gap-2">
          {/* What the graph did for this card, every figure from its run; the path's own chip until those runs are back. */}
          <ScreenContext value={false}>
            <GraphHelped
              site={store}
              item={item}
              fallback={<StoreQueryChip query={SCREEN_READS.path.query} params={{ card: item.card.id }} label="The path" run={detail.runs.path} />}
            />
          </ScreenContext>
          <Button
            data-tour="play"
            variant="secondary"
            size="sm"
            aria-expanded={open}
            onClick={() => {
              if (open) play.stop();
              else play.start();
              setOpen(!open);
            }}
          >
            {open ? "Hide why" : "Show why"}
          </Button>
        </span>
      </div>
      <div
        className={cn(
          "grid overflow-hidden rounded-(--radius-md) border border-border bg-surface max-tablet:grid-cols-1",
          model ? "grid-cols-[1fr_var(--hop-list-w)]" : "grid-cols-1",
        )}
      >
        {model ? (
          <div data-tour="why-model" className="min-w-0">
            {/* The model's read of the campus is not Review's figures: it never marks the screen ready. */}
            <ScreenContext value={false}>
              <ErrorBoundary fallback={() => <p className="p-4 type-copy-13 text-text-2">The 3D model could not load. The path is on the right.</p>}>
                <Suspense fallback={frame}>
                  <WhyModel items={items} item={item} steps={detail.path} play={play} hover={hover} />
                </Suspense>
              </ErrorBoundary>
            </ScreenContext>
          </div>
        ) : null}
        <div className={cn("p-2", model && "border-l border-border-subtle max-tablet:border-t max-tablet:border-l-0")}>
          <EvidencePath steps={detail.path} active={play.active ?? hover} playing={play.active} onHover={setHover} />
        </div>
      </div>
      {open ? <ShowWhy run={detail.runs.path} statement={statement ?? ""} params={{ card: item.card.id }} /> : null}
    </section>
  );
}

const isUnitMeter = (meter: string) => /-(AHU|FCU|MAU|ETS)-/.test(meter);

/**
 * The meter a fix here is measured on, as the measurement plan of this place names it: the plan frozen for the card's
 * own work order or, before it has one, for the latest fix measured on the same place (`web_today_outcome`'s meter).
 * Its own plan first; else the narrowest plan on the place (a unit's own meter), else the latest; null with no plan.
 */
function meterOf(detail: CardDetail | null): string | null {
  // An approved fix's own frozen plan names its meter before any result.
  const planned = detail?.measured.find((m) => m.own)?.planMeter;
  if (planned) return planned;
  const meters = (detail?.measured ?? []).filter((m) => m.outcome?.meter);
  return (meters.find((m) => m.own) ?? meters.find((m) => isUnitMeter(m.outcome?.meter ?? "")) ?? meters[0])?.outcome?.meter ?? null;
}

/** The meter in words: a unit's own meter or the building meter; its id is in the decision record. */
function meterWords(detail: CardDetail | null): string {
  const meter = meterOf(detail);
  return meter && isUnitMeter(meter) ? "the unit's own meter" : "the building meter";
}

/** The decision record as the copy's ledger holds it, with the meter the fix is measured on. */
function DecisionRecord({ card, meter }: { card: InboxCard; meter: string | null }) {
  const d = card.decision;
  const at = storeTime(d?.at);
  const lines = [
    `card           ${card.id}`,
    `finding        ${card.finding.id}`,
    `rule           ${card.finding.rule ?? "none"}`,
    `work order     ${card.work_order}`,
    `measured on    ${meter ?? "the building meter"}`,
    ...(d
      ? [`decision       ${d.id} (${d.kind})`, `decided by     ${d.role}`, `decided at     ${at ? `${dayYear(at)} ${time(at)} +03` : d.at}`]
      : ["decision       none yet"]),
    ...card.evidence.map((e, k) => `${k === 0 ? "evidence" : "        "}       ${e.query}`),
  ];
  return <pre className="mt-2 overflow-x-auto rounded-(--radius-md) bg-bg p-3 type-mono-12 text-text-2">{lines.join("\n")}</pre>;
}

/**
 * The decision, or what was decided: Approve and Dismiss on a new card; the receipt with Undo after an approval. When the
 * twin refuses the fix, Approve says so: with the repair the rule allows (recorded on the decision), as it stands, or,
 * where the rule lists no repair, anyway.
 */
function DecideFooter({
  item,
  store,
  busy,
  refused,
  twinRefuses,
  repair,
  onApprove,
  onDismiss,
  onMeasured,
}: {
  item: TodayItem;
  store: string;
  busy: boolean;
  refused: string | null;
  twinRefuses: boolean;
  repair: string | null;
  onApprove: (reason?: string) => void;
  onDismiss: () => void;
  onMeasured: () => void;
}) {
  const { card } = item;
  const at = storeTime(card.decision?.at);
  if (card.state === "new" || card.state === "suppressed")
    return (
      <footer className="flex flex-col gap-2.5 border-t border-border px-5 py-3">
        {refused ? (
          <p role="alert" className="flex items-start gap-1.5 type-copy-12 text-text">
            <CircleAlert aria-hidden className="mt-px size-(--icon-sm) shrink-0 text-text-2" />
            {refused}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="ghost" disabled={busy} onClick={onDismiss} aria-keyshortcuts="d">
            Dismiss…
          </Button>
          <span className="flex-1" />
          {twinRefuses && repair ? (
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => {
                onApprove();
              }}
            >
              As it stands
            </Button>
          ) : null}
          <Button
            data-tour="approve"
            variant="primary"
            disabled={busy}
            onClick={() => {
              onApprove(twinRefuses && repair ? repairReason(repair) : undefined);
            }}
            aria-keyshortcuts="a"
          >
            {twinRefuses ? (repair ? "Approve with the repair" : "Approve anyway") : "Approve"}
            <kbd aria-hidden className="type-mono-12 opacity-70">
              A
            </kbd>
          </Button>
        </div>
      </footer>
    );
  return (
    <footer className="flex flex-col gap-2 border-t border-border px-5 py-3">
      <div role="status" className="flex flex-col gap-1.5">
        <p className="flex items-center gap-2 type-label-14 text-text">
          {card.state === "approved" ? (
            <Clock aria-hidden className="size-(--icon) text-text-2" />
          ) : (
            <Check aria-hidden className="size-(--icon) text-text-2" />
          )}
          {card.state === "approved"
            ? `Approved${at ? ` ${time(at)}` : ""}`
            : card.state === "dismissed"
              ? `Dismissed: ${reasonWord(card.decision?.reason_code ?? null)}`
              : card.state === "withdrawn"
                ? "Approval withdrawn"
                : "Saving measured"}
        </p>
        {card.state === "withdrawn" ? <CardHistory card={card} /> : null}
        <p className="type-copy-12 text-text-2">
          {card.state === "approved"
            ? `Work order ${workOrderOf(card)} waits for the site team. Nothing changes in the building until they apply it.`
            : card.state === "dismissed"
              ? `Final: a dismissal has no undo.${card.decision?.reason ? ` “${card.decision.reason}”` : ""}`
              : card.state === "withdrawn"
                ? "The approval stays on record, superseded."
                : `Work order ${workOrderOf(card)} was applied and measured.`}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {card.state === "approved" ? (
          <Button
            variant="ghost"
            disabled={busy}
            icon={<Undo2 aria-hidden className="size-(--icon-sm)" />}
            onClick={() => {
              void withdrawCard(card, store);
            }}
          >
            Undo
          </Button>
        ) : null}
        <span className="flex-1" />
        {card.state === "approved" || card.state === "verified" ? (
          <>
            <WorkOrderButton item={item} site={store} />
            <Button variant="secondary" onClick={onMeasured}>
              See what is measured
            </Button>
          </>
        ) : null}
      </div>
    </footer>
  );
}

/** What an approval with the repair records on its decision, for the site team. */
const repairReason = (repair: string) => `With the repair the comfort guard asks for: ${repair}.`;

/** The right sheet: the Review stage (what approving does, the change, the record) and the Measured stage. */
function Sheet({ item, detail, copy, store }: { item: TodayItem; detail: CardDetail | null; copy: CopyState; store: string }) {
  const { card } = item;
  const [params, setParams] = useSearchParams();
  const proofs = useProofs(store);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const [dismissing, setDismissing] = useState(false);
  const stage = params.get("stage") === "measured" ? "measured" : "review";
  const setStage = (s: string) => {
    const n = new URLSearchParams(params);
    if (s === "measured") n.set("stage", "measured");
    else n.delete("stage");
    setParams(n, { replace: true });
  };
  const open = card.state === "new" || card.state === "suppressed";
  const preview = usePreview(store, card.id);
  const twinRefuses = open && preview?.verdict === "refused";
  const repair = repairOf(card, preview);
  const approve = (reason?: string) => {
    if (busy || !open) return;
    setBusy(true);
    setRefused(null);
    void approveCard(item, store, reason)
      .then((result) => {
        if (result.status === "refused") setRefused(`Not approved: ${result.reason}`);
      })
      .finally(() => {
        setBusy(false);
      });
  };
  // A approves, D opens Dismiss; never while typing or inside a dialog.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.target instanceof HTMLElement && e.target.closest("input, textarea, select, [role=dialog], [role=menu]")) return;
      if (!open || busy) return;
      if (e.key === "a") approve(twinRefuses && repair ? repairReason(repair) : undefined);
      else if (e.key === "d") setDismissing(true);
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  });
  const figure = figureOf(card.value, isRunning(card));
  return (
    <aside
      aria-label="Decide"
      className="flex w-(--sheet-w) shrink-0 flex-col border-l border-border bg-surface max-tablet:w-full max-tablet:border-t max-tablet:border-l-0"
    >
      <Tabs.Root value={stage} onValueChange={setStage} className="flex min-h-0 flex-1 flex-col">
        <div className="flex flex-col gap-2 border-b border-border-subtle px-5 pt-4 pb-3">
          <Tabs.List aria-label="Stage" className="inline-flex h-(--control-sm) w-fit items-center gap-0.5 rounded-(--radius-md) bg-overlay p-0.5">
            {[
              { v: "review", label: "Review" },
              { v: "measured", label: "Measured" },
            ].map((t) => (
              <Tabs.Trigger
                key={t.v}
                value={t.v}
                className="inline-flex h-full items-center rounded-(--radius-sm) px-3 type-label-13 text-text-2 hover:text-text data-[state=active]:bg-raised data-[state=active]:text-text data-[state=active]:shadow-e2"
              >
                {t.label}
              </Tabs.Trigger>
            ))}
          </Tabs.List>
          <CopyStrip copy={copy} />
        </div>
        <Tabs.Content value="review" className="min-h-0 flex-1 overflow-y-auto max-tablet:flex-none max-tablet:overflow-visible">
          {memoryOf(card) || approvalUndone(card) ? (
            <section className="px-5 pt-4">
              <MemoryPanel card={card} act={memoryActions(card, store)} />
            </section>
          ) : null}
          <SheetSection>
            {/* `data-agent-text`: the store's own words, quoted as written, not product copy. */}
            <ul data-agent-text="" className="flex flex-col gap-1" aria-label="What approving does">
              {effectLines(card).map((line) => (
                <li key={line} className="type-copy-13 text-pretty text-text">
                  {line}
                </li>
              ))}
            </ul>
            <p className="type-copy-12 text-text-2">
              {figure.kind === "none"
                ? ""
                : isWatched(card)
                  ? "No meter sees this place: it is watched, not measured. "
                  : `Measured on ${meterWords(detail)}. `}
              Barid never touches equipment.
            </p>
            <Disclosure summary="Show the graph change" buttonClassName="type-copy-12">
              <GraphChangeBlock item={item} />
            </Disclosure>
          </SheetSection>
          <section className="px-5 py-3">
            <Disclosure summary="Decision record">
              <DecisionRecord card={card} meter={meterOf(detail)} />
            </Disclosure>
          </section>
        </Tabs.Content>
        <Tabs.Content value="measured" className="min-h-0 flex-1 overflow-y-auto px-5 py-4 max-tablet:flex-none max-tablet:overflow-visible">
          {detail ? (
            <MeasuredPanel
              card={card.id}
              measured={detail.measured}
              run={detail.runs.measured}
              proofs={proofs}
              workOrder={workOrderOf(card)}
              watched={isWatched(card)}
            />
          ) : (
            <div role="status" aria-busy="true" aria-label="Reading what is measured" className="flex flex-col gap-3">
              <Skeleton className="w-2/3" />
              <Skeleton className="h-24 w-full" />
            </div>
          )}
        </Tabs.Content>
      </Tabs.Root>
      <DecideFooter
        item={item}
        store={store}
        busy={busy}
        refused={refused}
        twinRefuses={twinRefuses}
        repair={repair}
        onApprove={approve}
        onDismiss={() => {
          setDismissing(true);
        }}
        onMeasured={() => {
          setStage("measured");
        }}
      />
      {dismissing ? (
        <DismissDialog
          card={card}
          open
          onOpenChange={(o) => {
            if (!o) setDismissing(false);
          }}
          onDismiss={(code, note) => dismissCard(card, code, note, reasonWord(code), store)}
          onExpect={(fields) => expectCard(card, fields, store)}
        />
      ) : null}
    </aside>
  );
}

function ReviewLoading() {
  return (
    <div className="flex min-h-0 flex-1 max-tablet:flex-col" role="status" aria-busy="true" aria-label="Loading the card">
      <h1 className="sr-only">Loading the card</h1>
      <div className="flex flex-1 flex-col gap-4 px-6 pt-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="w-1/2" />
        <Skeleton className="h-(--why-model-h) w-full" />
      </div>
      <div className="flex w-(--sheet-w) flex-col gap-4 border-l border-border bg-surface p-5 max-tablet:w-full">
        <Skeleton className="w-2/3" />
        <Skeleton className="h-40 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- page

function ReviewScreen() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { hotel, store, home } = useReviewSite();
  const { copy, inbox, retry } = useInbox(store);
  const items = useMemo(() => (inbox.phase === "ready" ? inbox.value.items : []), [inbox]);
  const item = items.find((i) => i.card.id === id) ?? items.find((i) => i.card.judgment === id) ?? null;
  const detail = useCardDetail(item?.card.id ?? null, store);
  const all = params.get("from") === "all";
  // A card that is decided stays in the queue while it is open, so J and K keep their place.
  const queue = items.filter((i) => runningNew(i.card) || i.card.id === item?.card.id);
  const pos = item ? queue.indexOf(item) : -1;
  const prev = pos > 0 ? queue[pos - 1] : undefined;
  const next = pos >= 0 ? queue[pos + 1] : undefined;
  const left = items.filter((i) => runningNew(i.card)).length;
  useScreenReady(inbox.phase === "ready" && (item === null || detail.phase !== "loading"));

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.target instanceof HTMLElement && e.target.closest("input, textarea, select, [role=dialog], [role=menu]")) return;
      if (e.key === "j" && next) void navigate(reviewPath(next.card.id, all, hotel));
      else if (e.key === "k" && prev) void navigate(reviewPath(prev.card.id, all, hotel));
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [next, prev, navigate, all, hotel]);

  if (inbox.phase === "loading") return <ReviewLoading />;
  if (inbox.phase === "error")
    return (
      <EmptyState
        className="flex-1"
        icon={CircleAlert}
        title="Barid could not load this card"
        level={1}
        body={`${inbox.error.message} Nothing was approved or changed.`}
        action={
          <Button variant="secondary" onClick={retry}>
            Try again
          </Button>
        }
      />
    );
  if (!item)
    return (
      <EmptyState
        className="flex-1"
        icon={CircleAlert}
        title="Card not found"
        level={1}
        body={`Your copy has no card with this id. Open ${home.label} to see what needs you.`}
      />
    );

  const { card } = item;
  const valueChip = card.evidence.find((e) => e.fact === "value");
  const ready = detail.phase === "ready" ? detail.value : null;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <StaleBanner asOf={new Date(performance.timeOrigin + inbox.value.at)} />
      <OutdatedCopyBanner copy={copy} />
      <div className="flex min-h-0 flex-1 max-tablet:flex-col max-tablet:overflow-y-auto">
        <div className="min-w-0 flex-1 overflow-y-auto max-tablet:flex-none max-tablet:overflow-visible">
          <div className="flex flex-col gap-5 px-6 pt-4 pb-10 max-tablet:px-4">
            <div className="flex min-h-8 items-center gap-x-2 max-tablet:flex-wrap max-tablet:gap-y-2">
              <BackLink to={all ? "/today?list=all" : home.to} label={home.label} />
              <span className="type-copy-12 whitespace-nowrap tabular text-text-2">
                {runningNew(card)
                  ? `${String(queue.filter((i) => runningNew(i.card)).indexOf(item) + 1)} of ${String(left)}`
                  : left
                    ? `${String(left)} left`
                    : "None left"}
              </span>
              <IconButton
                label="Previous card"
                shortcut="K"
                size="sm"
                disabled={!prev}
                onClick={() => {
                  if (prev) void navigate(reviewPath(prev.card.id, all, hotel));
                }}
              >
                <ChevronUp className="size-(--icon)" />
              </IconButton>
              <IconButton
                label="Next card"
                shortcut="J"
                size="sm"
                disabled={!next}
                onClick={() => {
                  if (next) void navigate(reviewPath(next.card.id, all, hotel));
                }}
              >
                <ChevronDown className="size-(--icon)" />
              </IconButton>
              <span className="ml-auto max-tablet:ml-0 max-tablet:w-full">
                <Lifecycle card={card} />
              </span>
            </div>

            <header className="flex flex-col gap-3">
              <div className="flex items-start gap-3">
                {card.state === "approved" ? (
                  <Clock aria-hidden className="mt-1 size-(--icon-lg) shrink-0 text-text-2" />
                ) : (
                  <FaultMark card={card} size="lg" className="mt-1" />
                )}
                <div className="flex min-w-0 flex-col gap-1">
                  <h1 className="type-heading-24 text-balance text-text">{card.title}</h1>
                  <StorePlace item={item} short />
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pl-8">
                {card.evidence
                  .filter((e) => e.fact !== "value")
                  .map((e) => (
                    <StoreQueryChip key={`${e.fact}:${e.query}`} query={e.query} params={e.params} label={FACT_LABEL[e.fact]} />
                  ))}
                <Standing card={card} className="type-copy-12" />
              </div>
              <div className="pl-8">
                <StoreFigure
                  card={card.id}
                  figure={figureOf(card.value, isRunning(card))}
                  size="lg"
                  chip={valueChip ? <StoreQueryChip query={valueChip.query} params={valueChip.params} label={FACT_LABEL.value} /> : undefined}
                />
              </div>
              {runningNew(card) || card.state === "suppressed" ? (
                <div className="pl-8">
                  <TwinPreview site={store} card={card} />
                </div>
              ) : null}
            </header>

            {ready ? (
              <Why items={items} item={item} detail={ready} store={store} model={!hotel} />
            ) : detail.phase === "error" ? (
              <div className="rounded-(--radius-md) border border-border bg-surface">
                <EmptyState icon={CircleAlert} title="Barid could not read the path" alert body={`${detail.error.message} Nothing was changed.`} />
              </div>
            ) : (
              <div role="status" aria-busy="true" aria-label="Reading the path" className="flex flex-col gap-3">
                <Skeleton className="h-6 w-1/3" />
                <Skeleton className="h-(--why-model-h) w-full" />
              </div>
            )}

            <section aria-label="What the agent wrote">
              <Disclosure summary="What the agent wrote" buttonClassName="type-label-14">
                <div className="mt-2 flex max-w-(--measure) flex-col gap-2">
                  <div data-agent-text="" className="flex flex-col gap-2">
                    <p className="type-copy-14 text-text">{card.summary}</p>
                    <p className="type-copy-14 text-text">{card.recommended_action}</p>
                  </div>
                  <p className="type-copy-12 text-text-3">
                    {card.text_source === "model" ? "Worded by the model from the evidence above." : "Barid's fixed wording: the model did not word this card."}
                  </p>
                </div>
              </Disclosure>
            </section>
          </div>
        </div>
        <Sheet item={item} detail={ready} copy={copy} store={store} />
      </div>
    </div>
  );
}

/** Review: one finding on the visitor's copy, why Barid thinks so, the decision, and what has been measured. */
export function Review() {
  return (
    <ErrorBoundary
      fallback={(e, retry) => (
        <EmptyState
          className="flex-1"
          icon={CircleAlert}
          title="Barid could not load this card"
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
      <ReviewScreen />
    </ErrorBoundary>
  );
}
