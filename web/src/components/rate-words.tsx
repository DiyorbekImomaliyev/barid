import { PEG, usePrices } from "@/data/prefs";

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
