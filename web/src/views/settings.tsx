import { useEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router";

import { RateWords } from "@/components/value";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { toast } from "@/components/ui/toast-store";
import { useCampus } from "@/data/campus";
import { resetDecisions, useDecisions } from "@/data/decisions";
import { assumptionsOf } from "@/data/model";
import { PEG, resetPrefs, roleOf, setPrices, usePrices, useRole, type Currency } from "@/data/prefs";
import { setThemeName, useThemeName } from "@/lib/use-theme";

/** The default rate (the data's `tariff_qar_per_kwh`): Qatar's published business electricity price. */

function Block({ id, title, lead, children }: { id: string; title: string; lead: string; children: ReactNode }) {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-h`}
      className="grid scroll-mt-6 grid-cols-[minmax(0,16rem)_1fr] gap-8 border-t border-border-subtle py-6 first:border-t-0"
    >
      <div className="flex flex-col gap-1">
        <h2 id={`${id}-h`} className="type-heading-16 text-text">
          {title}
        </h2>
        <p className="type-copy-13 text-text-2">{lead}</p>
      </div>
      <div className="flex flex-col gap-4">{children}</div>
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
      className="flex items-center gap-2"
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

/**
 * Settings holds what this viewer can change, kept in this browser: prices and units (every money
 * figure's detail links here), the copy of decisions made here, and the appearance (the theme left the top bar).
 */
export function Settings() {
  const prices = usePrices();
  // The published rate the data carries; a rate the person sets replaces it everywhere.
  const storeRate = assumptionsOf(useCampus().data).tariff;
  const decisions = useDecisions();
  const role = roleOf(useRole());
  const theme = useThemeName();
  const rate = prices.tariff ?? storeRate;
  // The rate follows the currency; it is kept in QAR and shown at the peg.
  const usd = prices.currency === "USD";
  const unit = usd ? "$" : "QAR";

  const mine = [...decisions.keys()].length;
  const { hash } = useLocation();
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash]);
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col px-6 pt-5 pb-12">
        <header className="flex flex-col gap-1 pb-2">
          <h1 className="type-heading-24 text-text">Settings</h1>
          <p className="type-copy-14 text-text-2">Kept in this browser only. Nothing here changes Barid&rsquo;s data or what other people see.</p>
        </header>

        <Block id="prices" title="Prices" lead="The currency and the electricity rate every money figure uses. How the figures are worked out is in Savings.">
          <Row label="Currency" hint={`The Qatari riyal is pegged to the US dollar: ${String(PEG)} riyals to one dollar. Amounts convert at that fixed rate.`}>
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
              <>
                {unit} per kWh. The default is <RateWords tariff={storeRate} custom={false} />; if your bill differs, enter yours.
              </>
            }
          >
            <RateForm key={`${unit}-${String(rate)}`} usd={usd} rate={rate} storeRate={storeRate} custom={prices.tariff !== null} />
          </Row>
        </Block>

        <Block id="copy" title="Your decisions" lead="What you approved or dismissed in this browser. Barid's data keeps none of it.">
          <Row label="Decisions" hint="Approvals and dismissals you made since this tab opened. Forgetting them puts the findings back in Needs you.">
            <div className="flex items-center gap-3">
              <span className="type-copy-13 text-text tabular">{mine === 0 ? "None yet" : `${String(mine)} ${mine === 1 ? "decision" : "decisions"}`}</span>
              <Button
                variant="secondary"
                disabled={mine === 0}
                onClick={() => {
                  resetDecisions();
                  toast("Your decisions are forgotten. Barid's data is unchanged.");
                }}
              >
                Forget my decisions
              </Button>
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

        <Block id="appearance" title="Appearance" lead="Dark is the default; light suits a bright room or a printout.">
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
