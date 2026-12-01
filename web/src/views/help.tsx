import { CirclePlay } from "lucide-react";
import { Suspense, useEffect, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { startTour } from "@/components/tour-store";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";
import { useCampus } from "@/data/campus";
import { DEMO_STATEMENT } from "@/data/demo";
import { GLOSSARY } from "@/data/glossary";
import { dayTime, dayYear } from "@/lib/format";
import { RateWords } from "@/components/value";

function Block({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-h`} className="flex scroll-mt-6 flex-col gap-3 border-t border-border-subtle pt-6">
      <h2 id={`${id}-h`} className="type-heading-16 text-text">
        {title}
      </h2>
      {children}
    </section>
  );
}

const KEYS: [string, string][] = [
  ["/", "Search"],
  ["G then H", "Home (Today, or Tonight at the hotel)"],
  ["G then E · C · S · A", "Explore · Charts · Savings · Audit"],
  ["?", "This page"],
  ["← →", "Previous and next step, in Show why and in the tour"],
  ["Space", "Pause or play Show why"],
  ["Esc", "Close a popover, stop Show why, end the tour"],
];

/** About the data, the full version of the top bar's one statement. Every count is read from the store. */
function AboutData() {
  const cs = useCampus();
  const c = cs.data.campus;
  const sessions = new Set(cs.data.judgments.map((j) => j.session)).size;
  const days = cs.data.daily.map((d) => d.day).sort();
  const first = days[0] ?? "";
  const last = days[days.length - 1] ?? "";
  const hourStart = new Date(cs.data.series.start);
  return (
    <div className="flex max-w-(--measure) flex-col gap-3 type-copy-14 text-text-2">
      <p className="type-copy-14 text-text">{DEMO_STATEMENT}</p>
      <p id="data-campus">
        <span className="text-text">The campus.</span> A fictional Doha campus: {c.buildings.length} buildings, {c.rooms.length} rooms in {c.zones.length} room
        groups, {c.ahus.length} air units, {c.ets.length} cooling stations and one cooling plant. Daily cooling readings run from {dayYear(new Date(first))} to{" "}
        {dayYear(new Date(last))}; hourly readings, from {dayYear(hourStart)}, cover the Lecture Hall and Engineering Laboratories.
      </p>
      <p id="data-now">
        <span className="text-text">Today.</span> In this demo, today is {dayTime(cs.asOf)}: the moment Barid&rsquo;s AI agent last read the data. Replaying an
        earlier hour on the time bar moves away from it, and the top bar says so, with a way back.
      </p>
      <p id="data-findings">
        <span className="text-text">The findings.</span> They come from {sessions} recorded sessions of Barid&rsquo;s AI agent on that data. Each cites the
        queries it ran; Audit lists them, checks them, and gives the command that replays a session.
      </p>
      <p id="data-money">
        <span className="text-text">The money.</span> The meters measure cooling. Barid converts it to the electricity the cooling plant used to make it, then
        to money at <RateWords tariff={cs.facts.assumptions.tariff} custom={false} />.{" "}
        <Link to="/savings#assumptions" className="text-text underline decoration-dotted underline-offset-2">
          How the figures are worked out
        </Link>{" "}
        is in Savings; the rate and currency are yours to change in{" "}
        <Link to="/settings#prices" className="text-text underline decoration-dotted underline-offset-2">
          Settings
        </Link>
        .
      </p>
      <p id="data-hotel">
        <span className="text-text">The hotel.</span> A 300-room tower made up for the hotel screen, on the night of 30 Dec 2025. It has no meter history, so
        nothing there is measured.
      </p>
      <p id="data-samples">
        <span className="text-text">Samples.</span> Barid&rsquo;s data holds no dismissed findings and no notes yet. One dismissal and two disagreeing notes are
        added as samples so those states can be seen; Audit marks the dismissal as a sample row.
      </p>
    </div>
  );
}

export function Help() {
  const navigate = useNavigate();
  const { hash } = useLocation();
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash]);
  const terms = Object.entries(GLOSSARY).sort(([a], [b]) => a.localeCompare(b));
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-6 px-6 pt-5 pb-12">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-col gap-1">
            <h1 className="type-heading-24 text-text">Help</h1>
            <p className="type-copy-14 text-text-2">What the data is, what the words mean, and the keys.</p>
          </div>
          <Button
            variant="primary"
            icon={<CirclePlay aria-hidden className="size-(--icon-sm)" />}
            onClick={() => {
              startTour();
              void navigate("/today");
            }}
          >
            Take the tour
          </Button>
        </header>
        {/* The contents fill the right half, and stay in view while the text scrolls. */}
        <div className="grid grid-cols-[minmax(0,1fr)_16rem] items-start gap-10">
          <div className="flex min-w-0 flex-col gap-6">
            <Block id="data" title="About the data">
              <Suspense fallback={<Skeleton className="h-40 w-full" />}>
                <AboutData />
              </Suspense>
            </Block>
            <Block id="glossary" title="Glossary">
              <dl className="grid max-w-(--measure) grid-cols-[minmax(0,10rem)_1fr] gap-x-6 gap-y-3 type-copy-14">
                {terms.map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="text-text first-letter:uppercase">{k}</dt>
                    <dd className="text-text-2">{v}</dd>
                  </div>
                ))}
              </dl>
            </Block>
            <Block id="keys" title="Shortcuts">
              <dl className="grid max-w-(--measure) grid-cols-[minmax(0,10rem)_1fr] gap-x-6 gap-y-2 type-copy-14">
                {KEYS.map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt>
                      <kbd className="rounded-(--radius-sm) border border-border px-1.5 type-mono-12 text-text-2">{k}</kbd>
                    </dt>
                    <dd className="text-text-2">{v}</dd>
                  </div>
                ))}
              </dl>
            </Block>
          </div>
          <Contents terms={terms.map(([k]) => k)} />
        </div>
      </div>
    </div>
  );
}

const DATA_PARTS: [string, string][] = [
  ["data-campus", "The campus"],
  ["data-now", "Today"],
  ["data-findings", "The findings"],
  ["data-money", "The money"],
  ["data-hotel", "The hotel"],
  ["data-samples", "Samples"],
];

function Contents({ terms }: { terms: string[] }) {
  const link = "block py-0.5 type-copy-13 text-text-2 hover:text-text";
  return (
    <nav aria-label="On this page" className="sticky top-0 flex flex-col gap-4 border-l border-border-subtle pl-5">
      <div className="flex flex-col gap-1">
        <Link to="/help#data" className="type-label-13 text-text hover:underline">
          About the data
        </Link>
        {DATA_PARTS.map(([id, label]) => (
          <Link key={id} to={`/help#${id}`} className={link}>
            {label}
          </Link>
        ))}
      </div>
      <div className="flex flex-col gap-1">
        <Link to="/help#glossary" className="type-label-13 text-text hover:underline">
          Glossary
        </Link>
        <p className="type-copy-13 text-text-2">{terms.map((t) => t.replace(/^\w/, (c) => c.toUpperCase())).join(" · ")}</p>
      </div>
      <Link to="/help#keys" className="type-label-13 text-text hover:underline">
        Shortcuts
      </Link>
    </nav>
  );
}
