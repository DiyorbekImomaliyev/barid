import { ArrowLeft, Building2, CalendarDays, ChevronRight, Factory, Fan, Gauge, Layers, MapPin, SquareDashed } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import { Link } from "react-router";

import { StoreMoney } from "@/components/finding-card";
import { StoreQueryChip } from "@/components/query-chip";
import { Term } from "@/components/term";
import { Disclosure, InfoMark } from "@/components/ui/popover";
import { Tooltip } from "@/components/ui/tooltip";
import { StatusIcon, StatusPill } from "@/components/status";
import type { CardEvidence } from "@/data/contract";
import { coldWhileEmptyAt, useJudgment, wastingZonesAt, type ExploreFinding, type ExploreState } from "@/data/explore";
import { figureOf, needsYou } from "@/data/fields/today";
import { buildingOf, type Status } from "@/data/model";
import { affectedBy, kindOf } from "@/data/topology";
import { cn } from "@/lib/cn";
import { activeSchedule, scheduleWords } from "@/data/paths";
import { hourWords, spText, tempText, zoneReading } from "@/data/readings";
import { localDay, readingIndex, useNow } from "@/data/time";
import { dayTime, int } from "@/lib/format";

/** The panel's headlines are electricity; it says so once, beside the list. */
const UNIT = <span className="type-copy-12 text-text-2">kWh of electricity</span>;

function Section({ title, action, children }: { title: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <div className="flex h-6 items-center justify-between">
        <h3 className="type-label-13 text-text-2">{title}</h3>
        {action}
      </div>
      {children}
    </section>
  );
}

function Header({ icon: Icon, title, sub, right }: { icon: typeof Layers; title: string; sub: ReactNode; right?: ReactNode }) {
  return (
    <header className="flex flex-col gap-1.5">
      <div className="flex items-center gap-2">
        <Icon aria-hidden className="size-(--icon) text-text-2" />
        <h2 className="type-heading-16 text-text">{title}</h2>
      </div>
      <div className="flex items-center gap-2 type-copy-12 text-text-2">
        <span className="min-w-0 tabular">{sub}</span>
        <span className="ml-auto shrink-0">{right}</span>
      </div>
    </header>
  );
}

/**
 * While replaying, a place whose waste rule does not hold at that hour keeps its open finding
 * but says so, instead of showing "Wasting" for an hour that was not.
 */
function PillAt({ cs, status, zones, now }: { cs: ExploreState; status: Status; zones: string[]; now: { t: Date; latest: boolean } }) {
  const wasting = wastingZonesAt(cs.data.faults, now.t.getTime());
  if (now.latest || zones.some((z) => wasting.has(z))) return <StatusPill status={status} />;
  return (
    <span className="inline-flex h-5 items-center rounded-(--radius-full) bg-overlay px-2 type-label-12 whitespace-nowrap text-text-2">
      Not wasting at this hour
    </span>
  );
}

/** A series value for the hour that ends at the app time. */
const reading = (cs: ExploreState, t: number, id: string) => cs.data.series.streams[id]?.[readingIndex(cs.data, t)] ?? null;

/** The site calendar's kind of day, in the words the panel uses. */
const DAY_WORD: Readonly<Record<string, string>> = { term: "Term day", ramadan: "Ramadan day", break: "Break day" };
const CLASSES: Readonly<Record<string, string>> = { term: "Term timetable", ramadan: "Ramadan timetable", break: "None, a break" };

/** "Now · 08:00", or the replayed moment. */
const nowTitle = (now: { t: Date; latest: boolean }) => (now.latest ? "Now" : `At ${dayTime(now.t)}`);

/** A room group's temperature at the app time, tagged as a fact so the lanes and the Inspector cannot disagree. */
function ZoneTemp({ cs, id, t, cold }: { cs: ExploreState; id: string; t: number; cold: boolean }) {
  const r = zoneReading(cs.data, id, t);
  return (
    <span className={cn("tabular", cold ? "text-cold-fg" : "text-text")}>
      {r.temp === null ? "–" : <span data-fact={`zone.${id}.temp`}>{tempText(r.temp)}</span>}
      {r.temp === null ? null : "\u00a0°C"}
    </span>
  );
}

/** Plant › station › air units, in words. */
function CoolingFrom({ cs, ahus, building, zones = [] }: { cs: ExploreState; ahus: string[]; building: string; zones?: string[] }) {
  const ets = cs.data.campus.ets.find((e) => e.building === building);
  const day = localDay(useNow(cs.data).t.getTime());
  const fcus = cs.data.campus.zones.filter((z) => zones.includes(z.id) && !z.ahu && z.terminal);
  const parts = [
    { w: cs.names.plant, id: cs.data.campus.plant.id },
    ets ? { w: cs.names.ets(ets.id), id: ets.id } : null,
    ahus.length ? { w: cs.names.ahus(ahus), id: ahus.join(", ") } : null,
  ].filter((x): x is { w: string; id: string } => Boolean(x));
  // The supply chain is drawn on the model (the blue path); its names are one click away.
  return (
    <Disclosure summary="Cooling from" buttonClassName="type-label-13 text-text-2">
      <p className="mt-2 flex flex-wrap items-center gap-1 type-copy-13 text-text">
        {parts.map((p, i) => (
          <span key={p.w} className="flex items-center gap-1">
            {i > 0 ? <ChevronRight aria-hidden className="size-(--icon-sm) text-text-3" /> : null}
            <Tooltip label={p.id}>
              <span tabIndex={0}>{p.w}</span>
            </Tooltip>
          </span>
        ))}
      </p>
      {fcus.map((z) => (
        <p key={z.id} className="type-copy-13 text-text-2" title={z.terminal ?? undefined}>
          {cs.names.zone(z.id)}: own fan coil, {scheduleWords(activeSchedule(cs.data.campus, [z.terminal ?? ""], day)?.name).toLowerCase()}
        </p>
      ))}
    </Disclosure>
  );
}

const FACT_LABEL: Readonly<Record<CardEvidence["fact"], string>> = { finding: "The finding", reason: "The reasoning", value: "The figure" };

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
        <span className="type-mono-12">{order.id}</span>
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

function FindingList({ cs, findings, selected, onSelect }: { cs: ExploreState; findings: readonly ExploreFinding[]; selected: string | null; onSelect: (id: string) => void }) {
  // The amounts stand on the latest data, so a replay leaves them out rather than show them at the wrong hour.
  const { latest } = useNow(cs.data);
  if (cs.inbox.phase === "loading") return <p className="type-copy-13 text-text-2">Reading your copy…</p>;
  if (cs.inbox.phase === "error") return <p className="type-copy-13 text-text-2">{cs.inbox.error.message}</p>;
  if (!findings.length) return <p className="type-copy-13 text-text-2">No open findings here.</p>;
  return (
    <div className="flex flex-col gap-2">
      {findings.map((f) => {
        const line = (
          <>
            <StatusIcon status={f.status} className="mt-0.5" />
            <span className="flex min-w-0 flex-1 flex-col gap-1">
              <span id={`f-${f.id}`} className="type-label-13 text-balance text-text">
                {f.title}
              </span>
              {latest ? <RowFigure finding={f} /> : null}
            </span>
          </>
        );
        if (f.id !== selected)
          return (
            <button
              key={f.id}
              type="button"
              onClick={() => {
                onSelect(f.id);
              }}
              className="flex w-full items-start gap-2.5 rounded-(--radius-md) border border-border-subtle bg-surface px-3 py-2.5 text-left hover:border-border-strong"
            >
              {line}
            </button>
          );
        return (
          <article
            key={f.id}
            data-card={f.id}
            aria-labelledby={`f-${f.id}`}
            aria-current="true"
            className="relative flex flex-col gap-2.5 rounded-(--radius-md) border border-border-strong bg-surface px-3 py-2.5"
          >
            <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-(--radius-full) bg-accent" />
            <div className="flex items-start gap-2.5">{line}</div>
            <div className="pl-6.5">
              <FindingRecord finding={f} />
            </div>
            <div className="flex items-center justify-end">
              <Link
                to={`/findings/${encodeURIComponent(f.id)}/review`}
                className="inline-flex h-(--control-sm) items-center rounded-(--radius-md) bg-accent-solid px-3 type-label-13 text-on-solid hover:bg-accent-solid-hover"
              >
                Review
              </Link>
            </div>
          </article>
        );
      })}
    </div>
  );
}

interface Common {
  cs: ExploreState;
  finding: string | null;
  onFinding: (id: string) => void;
}

/**
 * Site: the campus, its findings in Today's order, and its buildings as rows. The per-building
 * "extra cooling" bars are gone from the default view; buildings with no finding showed large numbers no card explained.
 */
export function SiteInspector({ cs, finding, onFinding, onBuilding }: Common & { onBuilding: (id: string) => void }) {
  return (
    <div className="flex flex-col gap-6 p-4">
      <Header
        icon={MapPin}
        title="QA-DOH Campus"
        sub={
          <>
            {cs.data.campus.buildings.length} buildings · {cs.data.campus.zones.length}{" "}
            <Term k="room group" className="text-text-3">
              room groups
            </Term>
          </>
        }
        right={<span>{cs.needs.filter((f) => needsYou(f.item.card)).length} need you</span>}
      />
      <Section title={`Findings · ${String(cs.needs.length)}`} action={UNIT}>
        <FindingList cs={cs} findings={cs.needs} selected={finding} onSelect={onFinding} />
      </Section>
      <Section title="Buildings">
        <ul className="-mx-2 flex flex-col">
          {cs.data.campus.buildings.map((b) => {
            const st = cs.twin.buildingStatus.get(b.id) ?? null;
            const n = cs.needs.filter((f) => f.building === b.id).length;
            return (
              <li key={b.id}>
                <button
                  type="button"
                  onClick={() => {
                    onBuilding(b.id);
                  }}
                  className="flex h-(--row) w-full items-center gap-2 rounded-(--radius-sm) px-2 text-left hover:bg-hover"
                >
                  <span className="flex w-4 justify-center">
                    {st ? <StatusIcon status={st} size="sm" /> : <Building2 aria-hidden className="size-(--icon-sm) text-text-3" />}
                  </span>
                  <span className="min-w-0 flex-1 truncate type-copy-13 text-text">{b.name}</span>
                  <span className="type-copy-12 text-text-2">{n ? `${String(n)} ${n === 1 ? "finding" : "findings"}` : ""}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </Section>
    </div>
  );
}

/** Building: its floors as rows, then where its cooling comes from. */
export function BuildingInspector({ cs, buildingId, finding, onFinding, onFloor }: Common & { buildingId: string; onFloor: (id: string) => void }) {
  const now = useNow(cs.data);
  const tNow = now.t.getTime();
  const b = cs.data.campus.buildings.find((x) => x.id === buildingId);
  if (!b) return null;
  const floors = cs.data.campus.floors.filter((f) => f.building === b.id).sort((p, q) => q.level - p.level);
  const zones = cs.data.campus.zones.filter((z) => floors.some((f) => f.id === z.floor));
  const ahus = [...new Set(zones.map((z) => z.ahu).filter((x): x is string => Boolean(x)))].sort();
  const findings = cs.needs.filter((f) => f.building === b.id);
  const st = cs.twin.buildingStatus.get(b.id) ?? null;
  return (
    <div className="flex flex-col gap-6 p-4">
      <Header
        icon={Building2}
        title={b.name}
        sub={`${String(floors.length)} floors · ${String(zones.length)} room groups · ${int(b.floor_area_m2)} m²`}
        right={st ? <PillAt cs={cs} status={st} zones={zones.map((z) => z.id)} now={now} /> : <span>No open findings</span>}
      />
      <Section title="Floors" action={<span className="type-copy-12 text-text-2">Coldest, {hourWords(tNow)}</span>}>
        <ul className="-mx-2 flex flex-col">
          {floors.map((f) => {
            const fs = cs.twin.floorStatus.get(f.id) ?? null;
            const n = findings.filter((x) => x.floors.includes(f.id)).length;
            const temps = cs.data.campus.zones
              .filter((z) => z.floor === f.id)
              .map((z) => zoneReading(cs.data, z.id, tNow).temp)
              .filter((v): v is number => v !== null);
            return (
              <li key={f.id}>
                <button
                  type="button"
                  onClick={() => {
                    onFloor(f.id);
                  }}
                  className="flex h-(--row-inbox) w-full items-center gap-2 rounded-(--radius-sm) px-2 text-left hover:bg-hover"
                >
                  <span className="flex w-4 justify-center">
                    {fs ? <StatusIcon status={fs} size="sm" /> : <Layers aria-hidden className="size-(--icon-sm) text-text-3" />}
                  </span>
                  <span className="min-w-0 flex-1 truncate type-copy-13 text-text">{cs.names.floor(f.id)}</span>
                  <span className="type-copy-12 text-text-2">{n ? `${String(n)} ${n === 1 ? "finding" : "findings"}` : ""}</span>
                  <span className="w-16 text-right type-label-13 tabular text-text">{temps.length ? `${Math.min(...temps).toFixed(1)}\u00a0°C` : "–"}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </Section>
      <Section title={`Findings · ${String(findings.length)}`} action={UNIT}>
        <FindingList cs={cs} findings={findings} selected={finding} onSelect={onFinding} />
      </Section>
      <CoolingFrom cs={cs} ahus={ahus} building={b.id} />
    </div>
  );
}

/** Floor: now, findings, room groups, cooling. A selected zone shows its own section first. */
export function FloorInspector({
  cs,
  floorId,
  zone,
  onZone,
  finding,
  onFinding,
}: Common & { floorId: string; zone: string | null; onZone: (id: string | null) => void }) {
  const now = useNow(cs.data);
  const tNow = now.t.getTime();
  const floor = cs.data.campus.floors.find((f) => f.id === floorId);
  const building = cs.data.campus.buildings.find((b) => b.id === floor?.building);
  if (!floor || !building) return null;
  // The cold colour holds only while the waste rule holds.
  const cold = coldWhileEmptyAt(cs.data.faults, tNow);
  const zones = cs.data.campus.zones.filter((z) => z.floor === floorId).sort((x, y) => x.id.localeCompare(y.id));
  const status = cs.twin.floorStatus.get(floorId) ?? null;
  const ahus = [...new Set(zones.map((z) => z.ahu).filter((x): x is string => Boolean(x)))].sort();
  const findings = cs.needs.filter((f) => f.floors.includes(floorId));
  const z = zones.find((x) => x.id === zone);

  if (z) {
    const r = zoneReading(cs.data, z.id, tNow);
    const rooms = cs.data.campus.rooms.filter((r) => r.zone === z.id);
    const cited = cs.needs.filter((f) => f.zones.includes(z.id));
    const on = z.ahu ? (reading(cs, tNow, `${z.ahu}.FAN_STATUS`) ?? 0) > 0.5 : false;
    const isCold = cold.has(z.id);
    const today = localDay(tNow - 1);
    const dayWord = cs.data.daily.get(today)?.day_type ?? "";
    return (
      <div className="flex flex-col gap-6 p-4">
        <button
          type="button"
          onClick={() => {
            onZone(null);
          }}
          className="-mb-3 inline-flex w-fit items-center gap-1 rounded-(--radius-sm) type-copy-12 text-text-2 hover:text-text"
        >
          <ArrowLeft aria-hidden className="size-(--icon-sm)" />
          {building.name} · {cs.names.floor(floor.id)}
        </button>
        <Header icon={SquareDashed} title={cs.names.zone(z.id)} sub={`${String(rooms.length)} rooms · ${int(z.area_m2)} m²`} />
        <Section title={nowTitle(now)}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 type-copy-13">
            <dt className="text-text-2">Temperature</dt>
            <dd>
              {r.temp === null ? <span className="text-text-2">No reading</span> : <ZoneTemp cs={cs} id={z.id} t={tNow} cold={isCold} />}{" "}
              <span className="type-copy-12 text-text-2">{hourWords(tNow)}</span>
            </dd>
            <dt className="text-text-2">Target</dt>
            <dd className="text-text">
              {r.target === null ? (
                "–"
              ) : (
                <>
                  <span
                    className="tabular"
                    data-fact={`zone.${z.id}.${r.targetWord === "in use" ? "occupied" : r.targetWord === "standby" ? "standby" : "off"}`}
                  >
                    {spText(r.target)}
                  </span>
                  {"\u00a0°C"} <span className="text-text-2">{r.targetWord === "in use" ? "in use" : r.targetWord === "standby" ? "empty" : "unit off"}</span>
                  {r.targetWord !== "in use" ? (
                    <span className="type-copy-12 text-text-2">
                      {" "}
                      · <span data-fact={`zone.${z.id}.occupied`}>{spText(r.occupied)}</span>
                      {"\u00a0°C"} with a class booked
                    </span>
                  ) : null}
                </>
              )}
            </dd>
            <dt className="text-text-2">Air unit</dt>
            <dd className="text-text">{z.ahu ? `${cs.names.ahu(z.ahu)} · ${on ? "Running" : "Off"}` : "Own fan coil"}</dd>
            <dt className="text-text-2">Classes</dt>
            <dd className="text-text">{CLASSES[dayWord] ?? "None, campus closed"}</dd>
          </dl>
          {isCold ? (
            <p className="flex items-center gap-1.5 type-copy-12 text-text-2">
              <span aria-hidden className="size-1.5 rounded-(--radius-full) bg-cold-fg" />
              Too cold while empty: cooling nobody needs
              <InfoMark label="Why too cold is not a comfort problem here">Nobody is in these rooms to feel it; the energy is the problem.</InfoMark>
            </p>
          ) : null}
        </Section>
        <Section title={`Findings · ${String(cited.length)}`} action={UNIT}>
          <FindingList cs={cs} findings={cited} selected={finding} onSelect={onFinding} />
        </Section>
        <Section title="Rooms">
          <ul className="flex flex-col gap-1 type-copy-13 text-text">
            {rooms.map((r) => (
              <li key={r.id} className="flex justify-between gap-2">
                <span>{r.name}</span>
                <span className="type-copy-12 tabular text-text-2">
                  {r.capacity} seats · {int(r.area_m2)} m²
                </span>
              </li>
            ))}
          </ul>
        </Section>
      </div>
    );
  }

  const temps = zones
    .map((x) => ({ z: x, t: zoneReading(cs.data, x.id, tNow).temp }))
    .filter((x): x is { z: (typeof zones)[number]; t: number } => x.t !== null);
  return (
    <div className="flex flex-col gap-6 p-4">
      <Header
        icon={Layers}
        title={`${building.name} · ${cs.names.floor(floor.id)}`}
        sub={`${String(zones.length)} room groups`}
        right={status ? <PillAt cs={cs} status={status} zones={zones.map((x) => x.id)} now={now} /> : <span>No open findings</span>}
      />
      <Section title={nowTitle(now)}>
        <ul className="flex flex-col gap-1.5 type-copy-13">
          {ahus.map((id) => {
            const on = (reading(cs, tNow, `${id}.FAN_STATUS`) ?? 0) > 0.5;
            return (
              <li key={id} className="flex items-center gap-2">
                <Fan aria-hidden className="size-(--icon-sm) text-text-3" />
                <Tooltip label={id}>
                  <span tabIndex={0} className="text-text">
                    {cs.names.ahu(id)}
                  </span>
                </Tooltip>
                <span className="ml-auto text-text">{on ? "Running" : "Off"}</span>
              </li>
            );
          })}
        </ul>
      </Section>
      <Section title={`Findings · ${String(findings.length)}`} action={UNIT}>
        <FindingList cs={cs} findings={findings} selected={finding} onSelect={onFinding} />
      </Section>
      <Section
        title={
          <Term k="room group" className="text-text-2">
            Room groups
          </Term>
        }
        action={
          zones.some((x) => cold.has(x.id)) ? (
            <span className="flex items-center gap-1.5 type-copy-12 text-text-2">
              <span aria-hidden className="size-1.5 rounded-(--radius-full) bg-cold-fg" />
              Too cold while empty
            </span>
          ) : undefined
        }
      >
        <ul className="-mx-2 flex flex-col">
          {zones.map((x) => {
            const st = cs.twin.zoneStatus.get(x.id) ?? null;
            const t = temps.find((y) => y.z.id === x.id)?.t ?? null;
            return (
              <li key={x.id}>
                <button
                  type="button"
                  onClick={() => {
                    onZone(x.id);
                  }}
                  className="flex h-(--row) w-full items-center gap-2 rounded-(--radius-sm) px-2 text-left hover:bg-hover"
                >
                  <span className="flex w-4 justify-center">
                    {st ? <StatusIcon status={st} size="sm" /> : <span className="size-1.5 rounded-(--radius-full) bg-border-strong" aria-hidden />}
                  </span>
                  <span className="min-w-0 flex-1 truncate type-copy-13 text-text" title={x.id}>
                    {cs.names.zone(x.id)}
                  </span>
                  <span className="w-16 text-right type-label-13">{t === null ? "–" : <ZoneTemp cs={cs} id={x.id} t={tNow} cold={cold.has(x.id)} />}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </Section>
      <CoolingFrom cs={cs} ahus={ahus} building={building.id} zones={zones.map((x) => x.id)} />
    </div>
  );
}

/**
 * A plant, station, unit or timetable selected in Connections. The same selection holds in the
 * 3D view and here: what it is, how it runs at the app time, and what it affects, counted from the store.
 */
export function EquipmentInspector({ cs, nodeId, finding, onFinding, onNode }: Common & { nodeId: string; onNode: (id: string) => void }) {
  const now = useNow(cs.data);
  const tNow = now.t.getTime();
  const c = cs.data.campus;
  const day = localDay(tNow - 1);
  const kind = kindOf(c, nodeId);
  if (!kind || kind === "zone" || kind === "room") return null;
  const reach = affectedBy(c, nodeId, day);
  const findings = cs.needs.filter((f) => f.zones.some((z) => reach.zones.includes(z)));
  const ets = c.ets.find((e) => e.id === nodeId);
  const ahu = c.ahus.find((a) => a.id === nodeId);
  const fcuZone = c.zones.find((z) => z.terminal === nodeId && !z.ahu);
  const sched = c.schedules.find((s) => s.id === nodeId);
  const building = ets?.building ?? (ahu ? buildingOf(cs.data, ahu.id)?.id : fcuZone ? buildingOf(cs.data, fcuZone.id)?.id : sched?.building) ?? null;
  const code = c.buildings.find((b) => b.id === building)?.code ?? "";
  const icon = kind === "plant" ? Factory : kind === "ets" ? Gauge : kind === "schedule" ? CalendarDays : Fan;
  const title =
    kind === "plant"
      ? cs.names.plant
      : ets
        ? cs.names.ets(ets.id)
        : ahu
          ? cs.names.ahu(ahu.id)
          : fcuZone
            ? `Own fan coil, ${cs.names.zone(fcuZone.id)}`
            : scheduleWords(sched?.name);
  const kindWord = kind === "plant" ? "District cooling plant" : kind === "ets" ? "Cooling station" : kind === "schedule" ? "Timetable" : "Air unit";
  const sub = building ? `${kindWord} · ${cs.names.building(building)}` : kindWord;
  const fan = reading(cs, tNow, `${nodeId}.FAN_STATUS`);
  const sat = reading(cs, tNow, `${nodeId}.SAT`);
  const meter = kind === "ets" ? reading(cs, tNow, `${code}-M-CHW`) : null;
  const followers = kind === "schedule" ? reach.units : [];
  const dayType = cs.data.daily.get(day)?.day_type ?? null;
  const children: { id: string; name: string }[] =
    kind === "plant"
      ? c.ets.map((e) => ({ id: e.id, name: cs.names.ets(e.id) }))
      : kind === "ets"
        ? reach.units.map((u) => ({ id: u, name: c.ahus.some((a) => a.id === u) ? cs.names.ahu(u) : "Own fan coil" }))
        : [];
  const counts: [string, number][] = [
    ["Cooling stations", kind === "plant" ? reach.ets.length : 0],
    ["Units", kind === "plant" || kind === "ets" || kind === "schedule" ? reach.units.length : 0],
    ["Room groups", reach.zones.length],
    ["Rooms", reach.rooms.length],
  ];
  return (
    <div className="flex flex-col gap-6 p-4">
      <Header icon={icon} title={title} sub={sub} />
      {fan !== null || meter !== null || (kind === "schedule" && dayType) ? (
        <Section title={nowTitle(now)}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 type-copy-13">
            {fan !== null ? (
              <>
                <dt className="text-text-2">Fan</dt>
                <dd className="text-text">{fan > 0.5 ? "Running" : "Off"}</dd>
              </>
            ) : null}
            {sat !== null ? (
              <>
                <dt className="text-text-2">Supply air</dt>
                <dd className="text-text tabular">{tempText(sat)}&nbsp;°C</dd>
              </>
            ) : null}
            {meter !== null ? (
              <>
                <dt className="text-text-2">Cooling</dt>
                <dd className="text-text tabular">
                  {int(meter)}&nbsp;kWh <span className="type-copy-12 text-text-2">{hourWords(tNow)}</span>
                </dd>
              </>
            ) : null}
            {kind === "schedule" && dayType ? (
              <>
                <dt className="text-text-2">Today</dt>
                <dd className="text-text">{DAY_WORD[dayType] ?? "Closed day"}</dd>
              </>
            ) : null}
          </dl>
        </Section>
      ) : null}
      <Section title="Affects">
        <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5 type-copy-13">
          {counts
            .filter(([, n]) => n > 0)
            .map(([w, n]) => (
              <Fragment key={w}>
                <dt className="text-text-2">{w === "Room groups" ? <Term k="room group">Room groups</Term> : w}</dt>
                <dd className="text-right text-text tabular">{n}</dd>
              </Fragment>
            ))}
        </dl>
      </Section>
      {followers.length ? (
        <Section title="Followed by">
          <ul className="flex flex-col gap-1 type-copy-13 text-text">
            {followers.map((u) => (
              <li key={u}>
                {c.ahus.some((a) => a.id === u) ? cs.names.ahu(u) : `Own fan coil, ${cs.names.zone(c.zones.find((z) => z.terminal === u)?.id ?? "")}`}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
      <Section title={`Findings · ${String(findings.length)}`} action={UNIT}>
        <FindingList cs={cs} findings={findings} selected={finding} onSelect={onFinding} />
      </Section>
      {children.length ? (
        <Section title="Feeds">
          <ul className="-mx-2 flex flex-col">
            {children.map((ch) => (
              <li key={ch.id}>
                <button
                  type="button"
                  onClick={() => {
                    onNode(ch.id);
                  }}
                  className="flex h-(--row) w-full items-center gap-2 rounded-(--radius-sm) px-2 text-left type-copy-13 text-text hover:bg-hover"
                >
                  {ch.name}
                  <ChevronRight aria-hidden className="ml-auto size-(--icon-sm) text-text-3" />
                </button>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
    </div>
  );
}
