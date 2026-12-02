import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { askCommand, datasetOf, factorsFromCards, factorsFromSentence, lastHourOf, recordedOf, type About } from "./about";

const read = (site: string, name: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/data/${site}/${name}`, import.meta.url)), "utf8"));

/** The sentence the campus's measured savings carry, as the bundle holds it. */
function campusSentence(): string {
  const nodes = readFileSync(fileURLToPath(new URL("../../../public/data/qa-doh-campus/nodes.jsonl", import.meta.url)), "utf8").split("\n");
  for (const line of nodes) {
    if (!line.includes("impact_assumptions")) continue;
    const props = (JSON.parse(line) as { props: { impact_assumptions?: string } }).props;
    if (props.impact_assumptions) return props.impact_assumptions;
  }
  throw new Error("no outcome in the bundle");
}

describe("the factors behind the figures", () => {
  it("are read from the sentence a measured saving carries, each with its source", () => {
    const f = factorsFromSentence(campusSentence());
    expect(f?.plantKwPerTr?.value).toBe(0.9);
    expect(f?.plantKwPerTr?.source).toContain("KAHRAMAA");
    expect(f?.tariff.value).toBe(0.13);
    expect(f?.tariff.source).toContain("GlobalPetrolPrices");
    expect(f?.grid.value).toBe(0.4606);
    expect(f?.grid.source).toContain("IEA");
  });

  it("are not guessed from a sentence of another shape", () => {
    expect(factorsFromSentence("Thermal saving at some factor")).toBeNull();
  });

  it("are worked back from the cards' own kWh, money and CO2 where no saving is measured", () => {
    const hotel = factorsFromCards(
      (readCards("qa-doh-hotel") as { value: unknown }[]).map((v) => ({ value: v.value })) as never,
    );
    expect(hotel?.tariff.value).toBe(0.13);
    expect(hotel?.grid.value).toBeCloseTo(0.4606, 2);
    expect(hotel?.plantKwPerTr).toBeNull();
    expect(factorsFromCards([])).toBeNull();
  });
});

function readCards(site: string): unknown[] {
  const nodes = readFileSync(fileURLToPath(new URL(`../../../public/data/${site}/nodes.jsonl`, import.meta.url)), "utf8").split("\n").filter(Boolean);
  const out: unknown[] = [];
  for (const line of nodes) {
    const n = JSON.parse(line) as { labels: string[]; props: Record<string, unknown> };
    if (!n.labels.includes("InboxItem")) continue;
    out.push({ value: { kwh: n.props.value_kwh ?? null, qar: n.props.value_qar ?? null, tco2: n.props.value_tco2 ?? null } });
  }
  return out;
}

describe("the data set", () => {
  it("reads the manifest of each site: name, simulated, source sentence, licence, real sources and counts", () => {
    for (const site of ["qa-doh-campus", "qa-doh-hotel"]) {
      const d = datasetOf(read(site, "manifest.json"));
      expect(d.id).toBe(site);
      expect(d.simulated).toBe(true);
      expect(d.source).toContain("Not measured data");
      expect(d.licence).toContain("CC BY 4.0");
      expect(d.sources.map((s) => s.title).join()).toContain("Open-Meteo");
      expect(d.labels.Meter).toBeGreaterThan(0);
      expect(d.nodes).toBeGreaterThan(1000);
    }
  });

  it("ends at the last hour of the readings", () => {
    expect(lastHourOf(read("qa-doh-campus", "hourly.json")).toISOString()).toBe(new Date("2026-10-31T23:00:00+03:00").toISOString());
  });
});

describe("the recorded answers and the command", () => {
  it("count the recordings and keep the costs that are stated", () => {
    const r = recordedOf([
      { question: "Q one", usage: { costUsd: 0.5 } },
      { question: "Q two", usage: { costUsd: null } },
    ]);
    expect(r).toEqual({ count: 2, costs: [0.5], question: "Q one" });
  });

  it("names the site's own data file and a recorded question, with quotes kept safe", () => {
    const about = {
      dataset: { store: "qa-doh-hotel.rl" },
      recorded: { count: 1, costs: [], question: 'Is "room 12" cold?' },
    } as unknown as About;
    expect(askCommand(about)).toBe('uv run barid agent ask --store stores/qa-doh-hotel.rl "Is \\"room 12\\" cold?"');
  });
});
