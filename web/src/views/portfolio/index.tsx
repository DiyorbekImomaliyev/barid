import { ArrowRight, Building2, CircleAlert, LoaderCircle } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";

import { CypherBlock, RunChip } from "@/components/query-chip";
import { Button } from "@/components/ui/button";
import { Disclosure } from "@/components/ui/popover";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { useScreenReady } from "@/data/fields/today";
import type { Site } from "@/data/prefs";
import { cn } from "@/lib/cn";
import { dateFormat, int, one, pluralise } from "@/lib/format";

import { causeWords, CHECKS, usePortfolio, type CauseRow, type MeasuredFix, type Portfolio as PortfolioData, type Ran, type RuleRow, type SiteCard } from "./data";

const monthFmt = dateFormat({ timeZone: "UTC", month: "short", year: "numeric" });
const monthOf = (month: string): string => monthFmt.format(new Date(`${month}-15T00:00:00Z`));

const HOME: Record<Site, { to: string; name: string }> = { campus: { to: "/today", name: "Today" }, hotel: { to: "/tonight", name: "Tonight" } };

/** A link into a site screen: it says it is opening the moment it is clicked, because the site's copy takes seconds to load. */
function OpenLink({ to, className, label, onOpen, children, ...rest }: { to: string; className?: string; label: string; onOpen: (label: string) => void; children: (busy: boolean) => ReactNode; "data-site"?: string }) {
  const [busy, setBusy] = useState(false);
  return (
    <Link
      to={to}
      className={className}
      aria-busy={busy}
      onClick={() => {
        setBusy(true);
        onOpen(label);
      }}
      {...rest}
    >
      {children(busy)}
    </Link>
  );
}

const Go = ({ busy }: { busy: boolean }) =>
  busy ? <LoaderCircle aria-hidden className="size-(--icon-sm) animate-spin" /> : <ArrowRight aria-hidden className="size-(--icon-sm)" />;

/** "zone_standby" reads "Zone standby". */
const words = (id: string) => {
  const w = id.replace(/_/g, " ");
  return w.charAt(0).toUpperCase() + w.slice(1);
};

/** A catalogue query that ran on the portfolio's copy, with its statement from the portfolio bundle. */
function Chip({ ran, label, data }: { ran: Ran; label: string; data: PortfolioData }) {
  const statement = data.statements.get(ran.query);
  return (
    <RunChip
      query={ran.query}
      params={ran.params}
      label={label}
      title={statement?.title ?? ran.query}
      statement={statement?.statement ?? ""}
      where="run on your copy of the portfolio graph"
      run={ran.result}
      className="w-fit"
    />
  );
}

/** The rules shown before "All rules". */
const TOP_RULES = 3;

/** Twelve months of electricity as small bars, every site on the same scale. */
function MonthBars({ site, peak }: { site: SiteCard; peak: number }) {
  const W = 120;
  const H = 28;
  const bar = W / Math.max(1, site.months.length);
  const first = site.months[0];
  const last = site.months.at(-1);
  const label = first && last ? `Electricity by month, ${monthOf(first.month)} to ${monthOf(last.month)}, on the scale both sites share` : "Electricity by month";
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${String(W)} ${String(H)}`} preserveAspectRatio="none" className="h-(--spark-h) w-(--spark-w) shrink-0 text-accent">
      {site.months.map((m, i) => {
        const height = peak > 0 ? Math.max(0.75, (m.kwh / peak) * H) : 0.75;
        return <rect key={m.month} x={i * bar + 0.5} y={H - height} width={bar - 1} height={height} rx={0.5} fill="currentColor" />;
      })}
    </svg>
  );
}

/** A measured fix in one line: what it was, the electricity it saved and the verdict. */
function FixLine({ fix }: { fix: MeasuredFix }) {
  return (
    <p className="type-copy-13 text-text-2">
      <span className="text-text">{words(fix.kind)}</span> saved <span className="tabular text-text">{int(fix.kwh)}</span>&nbsp;kWh
      {fix.includesZero ? ", range includes zero" : ""} · {fix.verdict.replace(/_/g, " ")}
    </p>
  );
}

function SiteTile({ site, peak, last, onOpen }: { site: SiteCard; peak: number; last: string; onOpen: (label: string) => void }) {
  const home = site.app ? HOME[site.app] : null;
  const body = (busy: boolean) => (
    <>
      <div className="flex items-start gap-2.5">
        <Building2 aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-3" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h3 className="type-heading-16 text-text">{site.name}</h3>
          <p className="type-copy-12 text-text-2">
            {pluralise(site.buildings, "building")} · <span className="tabular">{int(site.floorArea)}</span>&nbsp;m²
          </p>
        </div>
        {home ? (
          <span className="inline-flex items-center gap-1 type-label-13 text-text-2 group-hover:text-text">
            {home.name}
            <Go busy={busy} />
          </span>
        ) : null}
      </div>
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2 pl-6.5">
        <div className="flex flex-col gap-0.5">
          <span className="flex items-baseline gap-1.5">
            <span className="type-heading-24 tabular text-text" data-portfolio-kwh={site.site}>
              {int(site.kwh12)}
            </span>
            <span className="type-copy-13 text-text-2">kWh</span>
          </span>
          <span className="type-copy-12 text-text-2">
            12 months to {monthOf(last)}
            {site.kwhPerM2 === null ? "" : ` · ${one(site.kwhPerM2)} kWh/m²`}
          </span>
        </div>
        <MonthBars site={site} peak={peak} />
      </div>
      <div className="flex flex-col gap-1 pl-6.5">
        {site.fix ? <FixLine fix={site.fix} /> : <p className="type-copy-13 text-text-2">No fix measured yet.</p>}
        <p className="type-copy-12 text-text-2" data-counts={site.site}>
          {pluralise(site.openFindings, "finding")}
          {site.openCards === null ? "" : ` · ${pluralise(site.openCards, "card")} need a person`}
          {site.openKwhPerYear === null ? "" : ` · ${int(site.openKwhPerYear)} kWh a year`}
        </p>
      </div>
    </>
  );
  const tile = "flex flex-col gap-3 rounded-(--radius-md) border border-border bg-surface px-4 pt-3.5 pb-3";
  return home && site.app ? (
    <li>
      <OpenLink to={`${home.to}?site=${site.app}`} label={`Opening ${home.name}`} onOpen={onOpen} className={cn(tile, "group h-full hover:border-border-strong")} data-site={site.site}>
        {body}
      </OpenLink>
    </li>
  ) : (
    <li className={tile} data-site={site.site}>
      {body(false)}
    </li>
  );
}

/** Where a rule's findings are open: Explore on that site, at the first building where it has one open. */
function ruleHref(rule: RuleRow, sites: readonly SiteCard[]): string | null {
  const site = sites.find((s) => rule.sites.includes(s.site) && s.app);
  if (!site?.app) return null;
  const p = new URLSearchParams({ site: site.app });
  if (rule.openIn[0]) p.set("building", rule.openIn[0]);
  return `/explore?${p.toString()}`;
}

function RuleRowItem({ rule, sites, onOpen }: { rule: RuleRow; sites: readonly SiteCard[]; onOpen: (label: string) => void }) {
  const names = rule.sites.map((id) => sites.find((s) => s.site === id)?.name ?? id).join(" · ");
  const href = ruleHref(rule, sites);
  const cells = (busy: boolean) => (
    <>
      <span className="type-label-14 tabular text-text">
        {rule.kwhPerYear === null ? <span className="type-copy-13 text-text-2">Not priced</span> : `${int(rule.kwhPerYear)} kWh a year`}
      </span>
      <span className="flex min-w-0 items-center justify-between gap-2">
        <span className="flex min-w-0 flex-col">
          <span className="type-copy-13 text-text">{rule.title}</span>
          <span className="type-copy-12 text-text-2">
            {pluralise(rule.open, "finding")} · {names}
          </span>
        </span>
        {busy ? <Go busy /> : null}
      </span>
    </>
  );
  const row = "grid grid-cols-[9rem_1fr] items-center gap-x-3 px-4 py-2.5 max-tablet:grid-cols-[6.5rem_1fr]";
  return (
    <li className="not-first:border-t not-first:border-border-subtle" data-rule={rule.rule}>
      {href ? (
        <OpenLink to={href} label="Opening Explore" onOpen={onOpen} className={cn(row, "hover:bg-hover")}>
          {cells}
        </OpenLink>
      ) : (
        <div className={row}>{cells(false)}</div>
      )}
    </li>
  );
}

function CauseItem({ cause, sites, onOpen }: { cause: CauseRow; sites: readonly SiteCard[]; onOpen: (label: string) => void }) {
  const name = (id: string) => sites.find((s) => s.site === id)?.name ?? id;
  const fixed = new Set(cause.fixes.map((f) => f.site));
  const waiting = cause.places.filter((p) => !fixed.has(p.site));
  const fix = cause.fixes[0];
  const fixSite = fix ? sites.find((s) => s.site === fix.site) : undefined;
  return (
    <li className="flex flex-col gap-1.5 px-4 py-3 not-first:border-t not-first:border-border-subtle" data-cause={cause.cause}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <span className="type-label-14 text-text">{causeWords(cause.cause)}</span>
        <span className="type-copy-12 text-text-2">{cause.sites.length > 1 ? "On both sites" : `${name(cause.sites[0] ?? "")} only`}</span>
      </div>
      <p className="type-copy-12 text-text-2">
        {cause.places.map((p, i) => (
          <span key={p.site}>
            {i ? " · " : ""}
            {name(p.site)}: <span className="tabular">{int(p.open)}</span> open of <span className="tabular">{int(p.findings)}</span> findings
          </span>
        ))}
      </p>
      {fix ? (
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
          <p className="type-copy-13 text-text-2">
            Measured on {name(fix.site)}: saved <span className="tabular text-text">{int(fix.kwh)}</span>&nbsp;kWh
            {cause.fixes.length > 1 ? `, and ${pluralise(cause.fixes.length - 1, "more fix", "more fixes")}` : ""}.
            {waiting.length ? ` ${waiting.map((p) => name(p.site)).join(" and ")} has the same cause with no fix measured.` : ""}
          </p>
          {fixSite?.app ? (
            <OpenLink to={`/savings?site=${fixSite.app}`} label="Opening Savings" onOpen={onOpen} className="inline-flex items-center gap-1 type-label-13 text-accent hover:underline">
              {(busy) => (
                <>
                  Open the measured fix
                  <Go busy={busy} />
                </>
              )}
            </OpenLink>
          ) : null}
        </div>
      ) : (
        <p className="type-copy-13 text-text-2">No fix measured for it yet on either site.</p>
      )}
    </li>
  );
}

/** The same store on this device, over HTTP and Bolt on this machine, and in Neo4j Aura: the commands, no address. */
function ThreeWays({ data }: { data: PortfolioData }) {
  const { counts } = data.manifest;
  const shown = [data.runs.sites, data.runs.rules, data.runs.causes];
  return (
    <Disclosure summary="The same graph, three ways" className="max-w-(--measure)">
      <ol className="mt-2 flex flex-col gap-3 type-copy-13 text-text-2">
        <li>
          <span className="type-label-13 text-text">On this device.</span> The copy you are reading: the portfolio store, {int(counts.nodes)} nodes and{" "}
          {int(counts.relationships)} relationships, in Relate in your browser, read-only.
        </li>
        <li>
          <span className="type-label-13 text-text">Over HTTP and Bolt.</span> On your machine, loopback only and read-only:
          <pre className="mt-1 rounded-(--radius-sm) bg-bg p-2 type-mono-12 text-text-2">make serve{"\n"}uv run barid stores serve qa-doh-portfolio</pre>
        </li>
        <li>
          <span className="type-label-13 text-text">In Neo4j Aura.</span> <span className="type-mono-12">make aura</span> pushes this store and reads it back. In the
          console, the statements behind this screen:
          <div className="mt-2 flex flex-col gap-3">
            {shown.map((ran) => (
              <div key={ran.query} className="rounded-(--radius-sm) border border-border-subtle p-3">
                <CypherBlock id={ran.query} cypher={data.statements.get(ran.query)?.statement ?? ""} params={ran.params} />
              </div>
            ))}
          </div>
        </li>
      </ol>
    </Disclosure>
  );
}

function Header() {
  return (
    <header className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
      <div className="flex flex-col gap-1">
        <h1 className="type-heading-24 text-text">Portfolio</h1>
        <p className="type-copy-14 text-text-2">Two sites, one graph.</p>
      </div>
      <span data-simulated className="inline-flex h-5 items-center rounded-(--radius-full) bg-overlay px-2 type-label-12 whitespace-nowrap text-text-2">
        Simulated
      </span>
    </header>
  );
}

function Body({ data, onOpen }: { data: PortfolioData; onOpen: (label: string) => void }) {
  const last = data.months.at(-1) ?? data.sites[0]?.lastMonth ?? "";
  if (data.sites.length === 0) {
    return (
      <EmptyState
        level={2}
        icon={Building2}
        title="No site in the portfolio yet"
        body="The portfolio adds up every site store it was built from. This one holds none."
        action={
          <Link to="/today" className="type-label-13 text-text underline decoration-dotted underline-offset-2">
            Open Today
          </Link>
        }
      />
    );
  }
  const top = data.rules.slice(0, TOP_RULES);
  const rest = data.rules.slice(TOP_RULES);
  return (
    <>
      <section aria-labelledby="pf-sites" className="flex flex-col gap-2">
        <h2 id="pf-sites" className="sr-only">
          Sites side by side
        </h2>
        <ul className="grid gap-4 desktop:grid-cols-2">
          {data.sites.map((site) => (
            <SiteTile key={site.site} site={site} peak={data.peak} last={last} onOpen={onOpen} />
          ))}
        </ul>
        <div className="flex flex-wrap gap-2">
          <Chip ran={data.runs.sites} label="Sites" data={data} />
          <Chip ran={data.runs.energy} label="Electricity by month" data={data} />
          <Chip ran={data.runs.outcomes} label="Measured fixes" data={data} />
        </div>
      </section>

      <section aria-labelledby="pf-rules" className="flex flex-col gap-2">
        <h2 id="pf-rules" className="flex h-8 items-center type-label-14 text-text">
          Rules that waste the most
        </h2>
        {data.rules.length ? (
          <>
            <ul className="overflow-hidden rounded-(--radius-md) border border-border bg-surface">
              {top.map((rule) => (
                <RuleRowItem key={rule.rule} rule={rule} sites={data.sites} onOpen={onOpen} />
              ))}
            </ul>
            {rest.length ? (
              <Disclosure summary={`All ${String(data.rules.length)} rules`}>
                <ul className="mt-2 overflow-hidden rounded-(--radius-md) border border-border bg-surface">
                  {rest.map((rule) => (
                    <RuleRowItem key={rule.rule} rule={rule} sites={data.sites} onOpen={onOpen} />
                  ))}
                </ul>
              </Disclosure>
            ) : null}
          </>
        ) : (
          <p className="type-copy-13 text-text-2">No rule has an open finding on either site.</p>
        )}
        <Chip ran={data.runs.rules} label="Rules by waste" data={data} />
      </section>

      <section aria-labelledby="pf-causes" className="flex flex-col gap-2">
        {data.causes.length ? (
          <Disclosure summary={<span id="pf-causes">{`Causes that repeat (${String(data.causes.length)})`}</span>}>
            <ul className="mt-2 overflow-hidden rounded-(--radius-md) border border-border bg-surface">
              {data.causes.map((cause) => (
                <CauseItem key={cause.cause} cause={cause} sites={data.sites} onOpen={onOpen} />
              ))}
            </ul>
          </Disclosure>
        ) : (
          <p className="type-copy-13 text-text-2">No cause shows on more than one site.</p>
        )}
        <Chip ran={data.runs.causes} label="Causes" data={data} />
      </section>

      <footer className="flex flex-col gap-2 border-t border-border-subtle pt-4">
        <ThreeWays data={data} />
        <Disclosure summary="What the portfolio leaves out" className="max-w-(--measure)">
          <p className="mt-2 type-copy-13 text-text-2">
            Buildings and months only: nothing below a building, no guest data. Three store checks hold it on every build:{" "}
            <span className="type-mono-12 text-text">{CHECKS.join(", ")}</span>.
          </p>
        </Disclosure>
      </footer>
    </>
  );
}

function Loading() {
  return (
    <div className="flex flex-col gap-3" role="status" aria-busy="true" aria-label="Loading the portfolio">
      <Skeleton className="h-40 w-full" />
      <Skeleton className="h-32 w-full" />
    </div>
  );
}

/** Both sites side by side, read from the visitor's copy of the portfolio store: no site graph is loaded here. */
export function Portfolio() {
  const { read, retry } = usePortfolio();
  const [opening, setOpening] = useState<string | null>(null);
  useScreenReady(read.phase !== "loading");
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-6 px-6 pt-5 pb-12 max-tablet:px-4">
        <Header />
        {opening ? (
          <p role="status" className="inline-flex items-center gap-2 type-copy-13 text-text-2" data-opening>
            <LoaderCircle aria-hidden className="size-(--icon-sm) animate-spin" />
            {opening}...
          </p>
        ) : null}
        {read.phase === "loading" ? <Loading /> : null}
        {read.phase === "error" ? (
          <EmptyState
            level={2}
            alert
            icon={CircleAlert}
            title="Barid could not load the portfolio"
            body={`${read.error.message} Nothing was changed.`}
            action={
              <Button variant="secondary" onClick={retry}>
                Try again
              </Button>
            }
          />
        ) : null}
        {read.phase === "ready" ? <Body data={read.value} onOpen={setOpening} /> : null}
      </div>
    </div>
  );
}
