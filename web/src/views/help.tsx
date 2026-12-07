import { CirclePlay } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { startTour } from "@/components/tour-store";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";
import { RateWords } from "@/components/rate-words";
import { FIGURES, KEYS, KINDS, MEASURED_WORDS, WORDS } from "@/content/help";
import { DEMO_STATEMENT } from "@/data/demo";
import { useAbout, type About, type Factor } from "@/data/fields/about";
import { SITE } from "@/data/fields/bundle";
import { GLOSSARY } from "@/data/glossary";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";

function Block({ id, title, lead, children }: { id: string; title: string; lead?: string; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-h`} className="flex scroll-mt-6 flex-col gap-3 border-t border-border-subtle pt-6">
      <div className="flex flex-col gap-1">
        <h2 id={`${id}-h`} className="type-heading-16 text-text">
          {title}
        </h2>
        {lead ? <p className="type-copy-13 text-text-2">{lead}</p> : null}
      </div>
      {children}
    </section>
  );
}

const th = "py-2 pr-4 text-left type-label-13 text-text-2 font-normal";
const td = "py-2 pr-4 align-top type-copy-14";

function Kinds({ about }: { about: About | null }) {
  const measured = (about?.dataset.labels.Outcome ?? 0) > 0;
  return (
    <>
      <p className="max-w-(--measure) type-copy-14 text-text">{DEMO_STATEMENT}</p>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="What is simulated, as a table">
        <table className="w-full min-w-[34rem] border-collapse">
          <thead>
            <tr className="border-b border-border-subtle">
              <th className={th}>What</th>
              <th className={th}>Is</th>
              <th className={th}>How</th>
            </tr>
          </thead>
          <tbody>
            {KINDS.map((k) => (
              <tr key={k.what} className="border-b border-border-subtle last:border-b-0">
                <td className={`${td} text-text`}>{k.what}</td>
                <td className={`${td} whitespace-nowrap text-text`}>{k.kind}</td>
                <td className={`${td} text-text-2`}>{k.how}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {about ? (
        <ul className="flex max-w-(--measure) flex-col gap-1 type-copy-13 text-text-2">
          {measured ? (
            <>
              <li>{MEASURED_WORDS.measured}</li>
              <li>{MEASURED_WORDS.verified}</li>
            </>
          ) : (
            <li>{MEASURED_WORDS.nothing}</li>
          )}
          <li data-testid="made-by">{about.dataset.source}</li>
        </ul>
      ) : (
        <Skeleton className="h-10 w-full" />
      )}
    </>
  );
}

function sourceOf(f: Factor | null): string {
  return f?.source ?? FIGURES.notStated;
}

function Figures({ about }: { about: About | null }) {
  if (!about) return <Skeleton className="h-24 w-full" />;
  const f = about.factors;
  const values: Record<string, ReactNode> = {
    plant: f?.plantKwPerTr ? `${f.plantKwPerTr.value.toFixed(2)} kW per ton` : "–",
    tariff: f ? <RateWords tariff={f.tariff.value} custom={false} /> : "–",
    grid: f ? `${String(f.grid.value)} kg per kWh` : "–",
  };
  const sources: Record<string, string> = {
    plant: sourceOf(f?.plantKwPerTr ?? null),
    tariff: f ? sourceOf(f.tariff) : FIGURES.notStated,
    grid: f ? sourceOf(f.grid) : FIGURES.notStated,
  };
  return (
    <>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="The factors, as a table">
        <table className="w-full min-w-[34rem] border-collapse">
          <thead>
            <tr className="border-b border-border-subtle">
              <th className={th}>Step</th>
              <th className={th}>Value</th>
              <th className={th}>Source</th>
            </tr>
          </thead>
          <tbody>
            {FIGURES.steps.map((s) => (
              <tr key={s.key} className="border-b border-border-subtle last:border-b-0" data-step={s.key}>
                <td className={`${td} text-text`}>
                  {s.step}
                  <span className="block type-copy-12 text-text-2">{s.what}</span>
                </td>
                <td className={`${td} text-text tabular`}>{values[s.key]}</td>
                <td className={`${td} text-text-2`}>{sources[s.key]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="max-w-(--measure) type-copy-13 text-text-2">
        {FIGURES.money}{" "}
        <Link to="/settings#prices" className="text-text underline decoration-dotted underline-offset-2">
          Change the rate and currency in Settings
        </Link>
        .
      </p>
    </>
  );
}

export function Help() {
  const navigate = useNavigate();
  const { hash } = useLocation();
  const site = useSite();
  const about = useAbout(site === "hotel" ? HOTEL_SITE : SITE);
  const ready = about.phase === "ready" ? about.value : null;
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash, ready]);
  const terms = WORDS.filter((w) => w.where === "both" || w.where === site).sort((a, b) => a.term.localeCompare(b.term));
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-6 px-6 pt-5 pb-12 max-tablet:px-4">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-col gap-1">
            <h1 className="type-heading-24 text-text">Help</h1>
            <p className="type-copy-14 text-text-2">What is simulated and what is measured, how the figures are counted, what the words mean, and the keys.</p>
          </div>
          <Button
            variant="primary"
            icon={<CirclePlay aria-hidden className="size-(--icon-sm)" />}
            onClick={() => {
              startTour();
              void navigate(site === "hotel" ? "/tonight" : "/today");
            }}
          >
            Take the tour
          </Button>
        </header>
        {about.phase === "error" ? <p className="type-copy-13 text-text-2">Barid could not read this site&rsquo;s data: {about.error.message}</p> : null}
        {/* The contents fill the right half, and stay in view while the text scrolls. */}
        <div className="grid grid-cols-[minmax(0,1fr)_16rem] items-start gap-10 max-tablet:grid-cols-1">
          <div className="flex min-w-0 flex-col gap-6">
            <Block id="data" title="Simulated or measured">
              <Kinds about={ready} />
            </Block>
            <Block id="figures" title="How the figures are counted" lead={FIGURES.lead}>
              <Figures about={ready} />
            </Block>
            <Block id="glossary" title="Glossary">
              <dl className="grid max-w-(--measure) grid-cols-[minmax(0,10rem)_1fr] gap-x-6 gap-y-3 type-copy-14 max-tablet:grid-cols-1 max-tablet:gap-y-1">
                {terms.map((w) => (
                  <div key={w.term} className="contents">
                    <dt className="text-text">{w.term}</dt>
                    <dd className="text-text-2 max-tablet:mb-2">{typeof w.line === "string" ? w.line : GLOSSARY[w.line.of]}</dd>
                  </div>
                ))}
              </dl>
            </Block>
            <Block id="keys" title="Shortcuts">
              <dl className="grid max-w-(--measure) grid-cols-[minmax(0,10rem)_1fr] gap-x-6 gap-y-2 type-copy-14 max-tablet:grid-cols-1 max-tablet:gap-y-1">
                {KEYS.map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt>
                      <kbd className="rounded-(--radius-sm) border border-border px-1.5 type-mono-12 text-text-2">{k}</kbd>
                    </dt>
                    <dd className="text-text-2 max-tablet:mb-2">{v}</dd>
                  </div>
                ))}
              </dl>
            </Block>
          </div>
          <Contents terms={terms.map((w) => w.term)} />
        </div>
      </div>
    </div>
  );
}

const PARTS: [string, string][] = [
  ["data", "Simulated or measured"],
  ["figures", "How the figures are counted"],
];

function Contents({ terms }: { terms: string[] }) {
  const link = "block py-0.5 type-copy-13 text-text-2 hover:text-text";
  return (
    <nav aria-label="On this page" className="sticky top-0 flex flex-col gap-4 border-l border-border-subtle pl-5 max-tablet:hidden">
      <div className="flex flex-col gap-1">
        {PARTS.map(([id, label]) => (
          <Link key={id} to={`/help#${id}`} className="type-label-13 text-text hover:underline">
            {label}
          </Link>
        ))}
      </div>
      <div className="flex flex-col gap-1">
        <Link to="/help#glossary" className="type-label-13 text-text hover:underline">
          Glossary
        </Link>
        <p className={link}>{terms.join(" · ")}</p>
      </div>
      <Link to="/help#keys" className="type-label-13 text-text hover:underline">
        Shortcuts
      </Link>
    </nav>
  );
}
