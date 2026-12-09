import { PEG, type Currency } from "@/data/prefs";
import { dollars, int, roughly } from "@/lib/format";

/**
 * Money for an electricity figure, in QAR: the viewer's own rate when set, else the store's price for the figure, scaled
 * to the kWh shown (`shown`, the rough figure an estimate reads as). Null when the store priced nothing.
 */
export function moneyQar(kwh: number, qar: number | null, tariff: number | null, shown: number = kwh): number | null {
  if (tariff !== null) return shown * tariff;
  return qar === null || !kwh ? qar : (qar * shown) / kwh;
}

/** An amount in QAR as the viewer reads it: "$1,342" or "QAR 4,885"; `rough` keeps two significant figures. */
export function moneyText(amountQar: number, currency: Currency, rough = false): string {
  const say = (v: number) => (rough ? roughly(v) : v);
  return currency === "USD" ? `$${dollars(say(amountQar / PEG) * PEG)}` : `QAR\u00a0${int(say(amountQar))}`;
}
