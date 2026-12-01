import { Term } from "@/components/term";
import { FRAME, type Basis, type Money as MoneyFigure } from "@/data/campus";
import type { F } from "@/data/facts";
import { PEG, usePrices } from "@/data/prefs";
import { cn } from "@/lib/cn";
import { dollars } from "@/lib/format";

/** Money in the viewer's currency (Settings, "Prices"): US dollars at the fixed peg (the default), or QAR. */
export function Money({ f, className }: { f: F; className?: string }) {
  const { currency } = usePrices();
  // The tagged part is the number only, so a figure check compares like with like in either currency.
  return (
    <span className={cn("tabular whitespace-nowrap", className)}>
      {currency === "USD" ? (
        <>
          $<span data-fact={f.key}>{dollars(f.value)}</span>
        </>
      ) : (
        <>
          QAR&nbsp;<span data-fact={f.key}>{f.text}</span>
        </>
      )}
    </span>
  );
}

/**
 * The rate, said once with both currencies when the reader sees dollars: "$0.036 per kWh of electricity
 * (QAR 0.13), Qatar's published business rate".
 */
export function RateWords({ tariff, custom }: { tariff: number; custom: boolean }) {
  const { currency } = usePrices();
  const qar = `QAR\u00a0${tariff.toFixed(custom ? 3 : 2)}`;
  return (
    <>
      {currency === "USD" ? `$${(tariff / PEG).toFixed(3)} per kWh of electricity (${qar})` : `${qar} per kWh of electricity`},{" "}
      {custom ? "the rate you set" : "Qatar\u2019s published business rate"}
    </>
  );
}

/** A share of a building's cooling, "12 %". */
export function Share({ f, className }: { f: F; className?: string }) {
  return (
    <span className={cn("tabular whitespace-nowrap", className)}>
      <span data-fact={f.key}>{f.text}</span>&nbsp;%
    </span>
  );
}

/**
 * How Barid knows a figure, in one word, defined on the word. `of` names the fact it qualifies, so
 * a figure check can hold a figure to one basis on every screen.
 */
export function BasisWord({ basis, of, plain = false, className }: { basis: Basis; of?: string; plain?: boolean; className?: string }) {
  return (
    <span data-basis-of={of} data-basis={of ? basis : undefined} className="inline-flex">
      {/* Inside a row that is itself a button, the word is plain text (a button cannot hold one); the row opens the detail. */}
      {plain ? (
        <span className={cn("type-copy-12 text-text-2", className)}>{basis}</span>
      ) : (
        <Term k={basis} className={cn("type-copy-12 text-text-2", className)}>
          {basis}
        </Term>
      )}
    </span>
  );
}

/**
 * A finding's one headline figure: kWh of electricity, its period in words and its basis
 * word, the same on every screen. `money` adds the money once, small, after it ("about $1,342"); a figure never shows
 * it twice. `id` (the finding) lets a figure check hold the headline to one figure, frame and basis everywhere.
 * `size`: "sm" in rows, "md" on cards, "lg" on Review, the record and Savings.
 */
export function ValueFigure({
  m,
  id,
  size = "md",
  basis = true,
  plain = false,
  money = false,
  className,
}: {
  m: MoneyFigure;
  id?: string;
  size?: "sm" | "md" | "lg";
  basis?: boolean;
  plain?: boolean;
  money?: boolean;
  className?: string;
}) {
  if (m.kind === "none") return <span className={cn("type-copy-13 text-text-2", className)}>{FRAME.none}</span>;
  const lead = size === "lg" ? "type-heading-24 text-text" : size === "md" ? "type-heading-20 text-text" : "type-label-13 text-text";
  const frame = size === "sm" ? "type-copy-12 text-text-2" : "type-copy-13 text-text-2";
  const b = basis ? m.basis : null;
  return (
    <span
      data-headline={id}
      data-headline-fact={id ? m.kwh.key : undefined}
      data-headline-kwh={id ? m.kwh.value : undefined}
      data-headline-qar={id && money ? m.qar.value : undefined}
      className={cn("flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5", className)}
    >
      <span className={cn("tabular whitespace-nowrap", lead)}>
        <span data-fact={m.kwh.key}>{m.kwh.text}</span>&nbsp;kWh
      </span>
      <span className={frame} data-headline-frame={id ? "" : undefined}>
        {m.frame}
      </span>
      {b ? <BasisWord basis={b} of={m.kwh.key} plain={plain} className="ml-0.5" /> : null}
      {money ? (
        <span className={frame} data-headline-money={id ? "" : undefined}>
          · about <Money f={m.qar} />
        </span>
      ) : null}
    </span>
  );
}
