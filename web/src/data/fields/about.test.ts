import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { askCommand, datasetOf, factorsFromSentence, factorsOf, lastHourOf, recordedOf, type About } from "./about";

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

  it("are stated by every site's manifest in the words a measured saving carries", () => {
    expect((read("qa-doh-campus", "manifest.json") as { impact_assumptions: string }).impact_assumptions).toBe(campusSentence());
    for (const site of ["qa-doh-campus", "qa-doh-hotel"]) {
      const f = factorsOf(read(site, "manifest.json"));
      expect(f?.plantKwPerTr?.value, site).toBe(0.9);
      expect(f?.tariff.value, site).toBe(0.13);
      expect(f?.grid.value, site).toBe(0.4606);
      expect(f?.grid.source, site).toContain("IEA");
    }
    expect(factorsOf({})).toBeNull();
  });
});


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

describe("the factor sentence's sources", () => {
  it("keeps the brackets inside a source whole", () => {
    const f = factorsFromSentence(
      "Thermal saving (kWh_th) to plant electricity at 0.90 kW/TR, COP 3.9 (KAHRAMAA planning figure (DC workshop, 2014)); " +
        "electricity to CO2 at 0.4606 kg/kWh (IEA (2025), Qatar); electricity to money at an illustrative 0.130 QAR/kWh (a price, 2026).",
    );
    expect(f?.plantKwPerTr?.source).toBe("KAHRAMAA planning figure (DC workshop, 2014)");
    expect(f?.grid.source).toBe("IEA (2025), Qatar");
    expect(f?.tariff).toEqual({ value: 0.13, source: "a price, 2026" });
  });
});
