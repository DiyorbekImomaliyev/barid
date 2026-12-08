import { Copy } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router";

import { RateWords } from "@/components/rate-words";
import { Button } from "@/components/ui/button";
import { InfoMark } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { Skeleton } from "@/components/ui/states";
import { toast } from "@/components/ui/toast-store";
import { APPEARANCE, COUNT_WORDS, DECISIONS, LIVE, PRICES, SETTINGS_INTRO, SOURCES } from "@/content/settings";
import { forgetDecisions, useKeptDecisions } from "@/data/decisions";
import { askCommand, useAbout, type About } from "@/data/fields/about";
import { SITE } from "@/data/fields/bundle";
import { HOTEL_SITE } from "@/data/hotel";
import { PEG, resetPrefs, roleOf, setPrices, usePrices, useRole, useSite, type Currency } from "@/data/prefs";
import { dayTime } from "@/lib/format";
import { setThemeName, useThemeName } from "@/lib/use-theme";

function Block({ id, title, lead, children }: { id: string; title: string; lead: string; children: ReactNode }) {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-h`}
      className="grid scroll-mt-6 grid-cols-[minmax(0,16rem)_1fr] gap-8 border-t border-border-subtle py-6 first:border-t-0 max-tablet:grid-cols-1 max-tablet:gap-4"
    >
      {/* The section's one sentence sits behind its mark: the first view is the title and the controls. */}
      <div className="flex items-center gap-1.5 self-start">
        <h2 id={`${id}-h`} className="type-heading-16 text-text">
          {title}
        </h2>
        <InfoMark label={`About ${title}`}>{lead}</InfoMark>
      </div>
      <div className="flex min-w-0 flex-col gap-4">{children}</div>
    </section>
  );
}

function Row({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="type-label-13 text-text">{label}</span>
      {children}
      {hint ? <span className="type-copy-12 text-text-2">{hint}</span> : null}
    </div>
  );
}

/** The rate, typed in the chosen currency and kept in QAR (keyed by currency and rate, so it resets when either changes). */
function RateForm({ usd, rate, storeRate, custom }: { usd: boolean; rate: number; storeRate: number; custom: boolean }) {
  const unit = usd ? "$" : "QAR";
  const [draft, setDraft] = useState(usd ? (rate / PEG).toFixed(4) : rate.toFixed(3));
  return (
    <form
      className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        const v = Number(draft);
        const qar = usd ? v * PEG : v;
        if (!Number.isFinite(v) || qar <= 0 || qar > 5) {
          toast(usd ? "Enter a rate between $0 and $1.37 per kWh." : "Enter a rate between 0 and 5 QAR per kWh.");
          return;
        }
        setPrices({ tariff: Math.abs(qar - storeRate) < 1e-9 ? null : qar });
        toast(`Rate set to ${usd ? "$" : "QAR "}${v.toFixed(usd ? 4 : 3)} per kWh. Every money figure now uses it.`);
      }}
    >
      <label className="flex h-(--control) w-40 items-center gap-2 rounded-(--radius-md) border border-border bg-surface px-2.5 focus-within:border-border-strong">
        <span className="type-copy-13 text-text-2">{unit}</span>
        <input
          inputMode="decimal"
          aria-label={`Electricity rate, ${unit} per kWh`}
          value={draft}
          onChange={(e) => {
            setDraft(e.target.value);
          }}
          className="min-w-0 flex-1 bg-transparent type-copy-13 text-text tabular outline-none"
        />
      </label>
      <Button variant="secondary" type="submit">
        Use this rate
      </Button>
      {custom ? (
        <Button
          variant="ghost"
          onClick={() => {
            setPrices({ tariff: null });
          }}
        >
          Back to the default rate
        </Button>
      ) : null}
    </form>
  );
}

/** What a recorded answer cost, in the viewer's currency: the provider charges in US dollars, the riyal follows at the peg. */
function cost(usd: number, currency: Currency): string {
  return currency === "USD" ? `$${usd.toFixed(2)}` : `QAR\u00a0${(usd * PEG).toFixed(2)}`;
}

const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;

function recordedLine(a: About, currency: Currency): string {
  const { count, costs } = a.recorded;
  if (count === 0) return LIVE.noneRecorded;
  const base = `${LIVE.recordedIntro} This site has ${plural(count, "recording", "recordings")}.`;
  if (costs.length === 0) return `${base} Their cost was not recorded.`;
  const total = costs.reduce((x, y) => x + y, 0);
  const [low, high] = [Math.min(...costs), Math.max(...costs)];
  return `${base} Each cost ${cost(low, currency)} to ${cost(high, currency)} to record, ${cost(total / costs.length, currency)} on average, ${cost(total, currency)} in all.`;
}

function CopyCommand({ command }: { command: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex min-w-0 items-center gap-2">
      <code
        tabIndex={0}
        aria-label="Command to run on your own machine"
        className="min-w-0 flex-1 overflow-x-auto rounded-(--radius-md) border border-border bg-surface px-2.5 py-1.5 type-mono-12 whitespace-nowrap text-text"
        data-testid="ask-command"
      >
        {command}
      </code>
      <Button
        variant="secondary"
        icon={<Copy aria-hidden className="size-(--icon-sm)" />}
        onClick={() => {
          void navigator.clipboard.writeText(command).then(() => {
            setCopied(true);
          });
        }}
      >
        {copied ? "Copied" : "Copy"}
      </Button>
    </div>
  );
}

function countsLine(a: About): string {
  return COUNT_WORDS.flatMap((w) => {
    const n = a.dataset.labels[w.label];
    return n ? [plural(n, w.one, w.many)] : [];
  }).join(", ");
}

function SourcesRows({ a }: { a: About }) {
  const d = a.dataset;
  return (
    <>
      <Row label="Data set" hint={[d.schema ? `Schema ${d.schema}` : "", d.relate ? `relate-db ${d.relate}` : ""].filter(Boolean).join(", ")}>
        <span className="type-copy-13 text-text">
          {d.title}
          {d.simulated ? ", simulated" : ""}
        </span>
      </Row>
      <Row label="Last hour of data">
        <span className="type-copy-13 text-text tabular">{dayTime(a.lastHour)}</span>
      </Row>
      <Row
        label="What it holds"
        hint={`Your browser holds ${d.nodes.toLocaleString("en-GB")} nodes and ${d.relationships.toLocaleString("en-GB")} relationships of it.`}
      >
        <span className="type-copy-13 text-text">{countsLine(a)}</span>
      </Row>
      <Row label="Made by">
        <span className="type-copy-13 text-text-2">{d.source}</span>
      </Row>
      {d.sources.length > 0 ? (
        <Row label="Real data it was built on">
          <ul className="flex flex-col gap-1.5 type-copy-13 text-text-2">
            {d.sources.map((s) => (
              <li key={s.title}>
                {s.homepage ? (
                  <a href={s.homepage} target="_blank" rel="noreferrer" className="text-text underline decoration-dotted underline-offset-2">
                    {s.title}
                  </a>
                ) : (
                  <span className="text-text">{s.title}</span>
                )}
                {s.licence ? `. Licence: ${s.licence}.` : ""}
              </li>
            ))}
          </ul>
        </Row>
      ) : null}
      {d.licence ? (
        <Row label="Licence">
          <span className="type-copy-13 text-text-2">{d.licence}</span>
        </Row>
      ) : null}
    </>
  );
}

/** Which copies hold decisions made in this browser, in words. */
function keptWords(sites: readonly string[]): string {
  if (!sites.length) return "None in this browser";
  const names = sites.map((site) => (site === HOTEL_SITE ? "the hotel" : "the campus"));
  return `Made here, kept for ${names.join(" and ")}`;
}

/**
 * Settings holds what this viewer can change, kept in this browser: prices and units (every money figure's detail
 * links here), how a live question is asked, what the data is, the copy of decisions made here and the appearance.
 */
export function Settings() {
  const prices = usePrices();
  const hotel = useSite() === "hotel";
  const about = useAbout(hotel ? HOTEL_SITE : SITE);
  const kept = useKeptDecisions();
  const [forgetting, setForgetting] = useState<"ask" | "busy" | null>(null);
  const role = roleOf(useRole());
  const theme = useThemeName();
  const ready = about.phase === "ready" ? about.value : null;
  // The rate the data carries; a rate the person sets replaces it everywhere.
  const storeRate = ready?.factors?.tariff.value ?? null;
  const rate = prices.tariff ?? storeRate;
  // The rate follows the currency; it is kept in QAR and shown at the peg.
  const usd = prices.currency === "USD";
  const unit = usd ? "$" : "QAR";

  const { hash } = useLocation();
  useEffect(() => {
    if (hash && about.phase !== "loading") document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash, about.phase]);
  const wait = about.phase === "loading" ? <Skeleton className="h-16 w-full" /> : null;
  const failed = about.phase === "error" ? <p className="type-copy-13 text-text-2">Barid could not read this site&rsquo;s data: {about.error.message}</p> : null;
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col px-6 pt-5 pb-12 max-tablet:px-4">
        <header className="flex flex-col gap-1 pb-2">
          <div className="flex items-center gap-1.5">
            <h1 className="type-heading-24 text-text">Settings</h1>
            <InfoMark label="About Settings">{SETTINGS_INTRO}</InfoMark>
          </div>
        </header>

        <Block id="prices" title={PRICES.title} lead={PRICES.lead}>
          <Row label="Currency" hint={PRICES.pegHint(PEG)}>
            <Segmented<Currency>
              className="self-start"
              label="Currency"
              value={prices.currency}
              onChange={(v) => {
                setPrices({ currency: v });
              }}
              items={[
                { value: "QAR", label: "Qatari riyal (QAR)" },
                { value: "USD", label: "US dollars" },
              ]}
            />
          </Row>
          <Row
            label="Electricity rate"
            hint={
              ready?.factors ? (
                <span data-testid="rate-hint">
                  The default is <RateWords tariff={ready.factors.tariff.value} custom={false} />
                  {ready.factors.tariff.source ? ` (${ready.factors.tariff.source})` : ""}. {PRICES.rateHint}
                </span>
              ) : null
            }
          >
            {wait}
            {failed}
            {ready && !ready.factors ? <span className="type-copy-13 text-text-2">This site&rsquo;s data does not state a rate.</span> : null}
            {storeRate !== null && rate !== null ? (
              <RateForm key={`${unit}-${String(rate)}`} usd={usd} rate={rate} storeRate={storeRate} custom={prices.tariff !== null} />
            ) : null}
          </Row>
          <p className="type-copy-13 text-text-2">{PRICES.moneyIs}</p>
        </Block>

        <Block id="live" title={LIVE.title} lead={LIVE.lead}>
          {wait}
          {ready ? (
            <>
              <Row label="Recorded answers">
                <span className="type-copy-13 text-text-2" data-testid="recorded-line">
                  {recordedLine(ready, prices.currency)}
                </span>
              </Row>
              <Row label="Ask a live question" hint={`${LIVE.login} ${LIVE.paid} More in ${LIVE.guide}.`}>
                <span className="type-copy-13 text-text-2">{LIVE.askLive}</span>
                <CopyCommand command={askCommand(ready)} />
              </Row>
            </>
          ) : null}
        </Block>

        <Block id="sources" title={SOURCES.title} lead={SOURCES.lead}>
          {wait}
          {failed}
          {ready ? <SourcesRows a={ready} /> : null}
        </Block>

        <Block id="copy" title={DECISIONS.title} lead={DECISIONS.lead}>
          <Row label="Decisions" hint="Kept in your copy of each site, in this browser. Forgetting them puts the cards back as Barid's data has them.">
            <div className="flex flex-wrap items-center gap-3">
              <span className="type-copy-13 text-text" data-kept-decisions={kept?.length ?? ""}>
                {kept === null ? "Reading…" : keptWords(kept)}
              </span>
              {forgetting === "ask" ? (
                <>
                  <Button
                    variant="primary"
                    onClick={() => {
                      setForgetting("busy");
                      void forgetDecisions(kept ?? []).then(() => {
                        setForgetting(null);
                        toast("Your decisions are forgotten. Your copy is back to Barid's data.");
                      });
                    }}
                  >
                    Forget them
                  </Button>
                  <Button
                    variant="ghost"
                    onClick={() => {
                      setForgetting(null);
                    }}
                  >
                    Keep
                  </Button>
                </>
              ) : (
                <Button
                  variant="secondary"
                  disabled={!kept?.length || forgetting === "busy"}
                  onClick={() => {
                    setForgetting("ask");
                  }}
                >
                  Forget my decisions
                </Button>
              )}
            </div>
          </Row>
          <Row
            label="Settings and view"
            hint={`Viewing as ${role.name.toLowerCase()}. Resetting returns the default rate, US dollars and the facility manager's view.`}
          >
            <div>
              <Button
                variant="secondary"
                onClick={() => {
                  resetPrefs();
                  toast("Settings reset.");
                }}
              >
                Reset settings
              </Button>
            </div>
          </Row>
        </Block>

        <Block id="appearance" title={APPEARANCE.title} lead={APPEARANCE.lead}>
          <Row label="Theme">
            <Segmented<"dark" | "light">
              className="self-start"
              label="Theme"
              value={theme === "light" ? "light" : "dark"}
              onChange={(v) => {
                setThemeName(v);
              }}
              items={[
                { value: "dark", label: "Dark" },
                { value: "light", label: "Light" },
              ]}
            />
          </Row>
        </Block>
      </div>
    </div>
  );
}
