import { useEffect, useState } from "react";

import { openYourCopy } from "@/data/commands";
import { bundleFile } from "@/data/fields/bundle";
import { recordedAnswers } from "@/data/fields/ask";
import { useScreenReady, type Read } from "@/data/fields/today";
import type { Row } from "@/relate/types";

/**
 * What Settings and Help say about a site's data, read from the site's own bundle and from the visitor's copy of its
 * graph, never typed here:
 *
 * - `manifest.json`: the name, versions, counts, the sentence on where the data comes from, its sources and licence;
 * - `hourly.json`: the first and last hour of the readings;
 * - `sessions.json`: how many answers Ask Barid recorded, and what each cost;
 * - the copy: the three factors behind every electricity, money and CO2 figure, with their sources.
 */

/** What the command shows when no answer is recorded to borrow a real question from. */
const PLACEHOLDER_QUESTION = "your question";

type Json = Record<string, unknown>;

const map = (value: unknown): Json | null => (value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Json) : null);
const text = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);
const num = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

// --- The factors ---------------------------------------------------------------------------------------------------

/** One factor of the arithmetic, with the words the data gives for where it comes from. */
export interface Factor {
  value: number;
  /** Where it comes from, as the data words it; null where the data does not say. */
  source: string | null;
}

export interface Factors {
  /** Electricity the cooling plant draws per ton of refrigeration, kW (null where the data does not state it). */
  plantKwPerTr: Factor | null;
  /** The rate, QAR per kWh of electricity. */
  tariff: Factor;
  /** Kilograms of CO2 per kWh of electricity. */
  grid: Factor;
}

/**
 * The factors out of the sentence a measured saving carries (`impact_assumptions`):
 * "Thermal saving (kWh_th) to plant electricity at 0.90 kW/TR, COP 3.9 (source); electricity to CO2 at 0.4606 kg/kWh
 * (source); electricity to money at an illustrative 0.130 QAR/kWh (source). The money values ..."
 * Null when the sentence does not have this shape, so a changed sentence shows nothing rather than a wrong figure.
 */
export function factorsFromSentence(sentence: string): Factors | null {
  const plant = /plant electricity at ([\d.]+) kW\/TR[^(]*\(([^)]*)\)/.exec(sentence);
  const grid = /electricity to CO2 at ([\d.]+) kg\/kWh \(([^)]*)\)/.exec(sentence);
  const tariff = /electricity to money at an? (?:\w+ )?([\d.]+) QAR\/kWh \(([^)]*)\)/.exec(sentence);
  if (!grid?.[1] || !tariff?.[1]) return null;
  return {
    plantKwPerTr: plant?.[1] ? { value: Number(plant[1]), source: plant[2] ?? null } : null,
    grid: { value: Number(grid[1]), source: grid[2] ?? null },
    tariff: { value: Number(tariff[1]), source: tariff[2] ?? null },
  };
}

/**
 * Without a measured saving (the hotel has none yet), the factors worked back from the cards' own figures: money and
 * CO2 per kWh of electricity over every card that states all three (the totals, so each card's rounding evens out).
 * The data does not word their sources there.
 */
export function factorsFromCards(rows: readonly Row[]): Factors | null {
  const sum = { kwh: 0, qar: 0, tco2: 0 };
  for (const row of rows) {
    const v = map(row.value);
    const kwh = num(v?.kwh);
    const qar = num(v?.qar);
    const tco2 = num(v?.tco2);
    if (kwh === null || qar === null || tco2 === null || kwh <= 0) continue;
    sum.kwh += kwh;
    sum.qar += qar;
    sum.tco2 += tco2;
  }
  if (sum.kwh === 0) return null;
  return {
    plantKwPerTr: null,
    tariff: { value: Number((sum.qar / sum.kwh).toFixed(3)), source: null },
    grid: { value: Number(((sum.tco2 * 1000) / sum.kwh).toFixed(3)), source: null },
  };
}

async function factorsOf(site: string): Promise<Factors | null> {
  const copy = await openYourCopy(site);
  const outcomes = await copy.run("mv_outcomes", { limit: 50 });
  for (const row of outcomes.rows) {
    const sentence = text(row.impact_assumptions);
    const found = sentence ? factorsFromSentence(sentence) : null;
    if (found) return found;
  }
  const cards = await copy.run("agent_inbox", { building: null, limit: 500 });
  return factorsFromCards(cards.rows);
}

// --- The recorded answers ------------------------------------------------------------------------------------------

export interface Recorded {
  count: number;
  /** What each cost, US dollars, for the answers whose record states it. */
  costs: readonly number[];
  /** The shortest recorded question: a real one to put in the command. */
  question: string | null;
}

export function recordedOf(answers: readonly { question: string; usage: { costUsd: number | null } }[]): Recorded {
  return {
    count: answers.length,
    costs: answers.flatMap((a) => (a.usage.costUsd === null ? [] : [a.usage.costUsd])),
    question: answers.reduce<string | null>((short, a) => (short === null || a.question.length < short.length ? a.question : short), null),
  };
}

// --- The data set --------------------------------------------------------------------------------------------------

export interface Dataset {
  id: string;
  title: string;
  simulated: boolean;
  /** Where the data comes from and how it was made, in the manifest's own sentence. */
  source: string;
  licence: string | null;
  /** The real data it was calibrated on or built from, each with its own licence. */
  sources: readonly { title: string; licence: string | null; homepage: string | null }[];
  attributions: readonly string[];
  schema: string | null;
  relate: string | null;
  /** The graph the browser holds. */
  nodes: number;
  relationships: number;
  /** What the data holds, by label, as the store counts them. */
  labels: Readonly<Record<string, number>>;
  /** The store file the data was exported from, as the manifest names it. */
  store: string | null;
}

export function datasetOf(json: unknown): Dataset {
  const m = map(json);
  const provenance = map(m?.provenance);
  const counts = map(m?.counts);
  const storeCounts = map(m?.store_counts);
  const versions = map(m?.versions);
  const id = text(m?.id);
  const title = text(m?.title);
  const source = text(provenance?.source);
  if (!m || !id || !title || !source) throw new Error("manifest.json has no id, title or source sentence");
  const labels: Record<string, number> = {};
  for (const [name, n] of Object.entries(map(storeCounts?.labels) ?? {})) {
    const count = num(n);
    if (count !== null) labels[name] = count;
  }
  const sources = Array.isArray(provenance?.sources) ? provenance.sources : [];
  return {
    id,
    title,
    simulated: m.simulated === true,
    source,
    licence: text(provenance?.licence),
    sources: sources.flatMap((s) => {
      const d = map(s);
      const name = text(d?.title);
      return d?.kind === "dataset" && name ? [{ title: name, licence: text(d.licence), homepage: text(d.homepage) }] : [];
    }),
    attributions: Array.isArray(provenance?.attributions) ? provenance.attributions.filter((a): a is string => typeof a === "string") : [],
    schema: text(versions?.schema),
    relate: text(versions?.relate),
    nodes: num(counts?.nodes) ?? 0,
    relationships: num(counts?.relationships) ?? 0,
    labels,
    store: text(provenance?.store),
  };
}

/** The last hour the readings cover: `hourly.json` starts at `start` and has one reading per hour. */
export function lastHourOf(json: unknown): Date {
  const h = map(json);
  const start = text(h?.start);
  const hours = num(h?.hours);
  if (!start || hours === null || hours < 1 || Number.isNaN(new Date(start).getTime())) throw new Error("hourly.json has no start or hour count");
  return new Date(new Date(start).getTime() + (hours - 1) * 3_600_000);
}

export interface About {
  dataset: Dataset;
  lastHour: Date;
  recorded: Recorded;
  /** Null when neither a measured saving nor a card gives the figures. */
  factors: Factors | null;
}

async function read(site: string): Promise<About> {
  const [manifest, hourly, answers, factors] = await Promise.all([
    bundleFile("manifest.json", site),
    bundleFile("hourly.json", site),
    recordedAnswers(site),
    factorsOf(site).catch(() => null),
  ]);
  return { dataset: datasetOf(manifest), lastHour: lastHourOf(hourly), recorded: recordedOf(answers), factors };
}

const asError = (error: unknown) => (error instanceof Error ? error : new Error(String(error)));

/** What the data says about itself, for a site's bundle (`qa-doh-campus`, `qa-doh-hotel`). */
export function useAbout(site: string): Read<About> {
  const [state, setState] = useState<{ site: string; read: Read<About> }>({ site, read: { phase: "loading" } });
  useEffect(() => {
    let live = true;
    read(site).then(
      (value) => {
        if (live) setState({ site, read: { phase: "ready", value } });
      },
      (error: unknown) => {
        if (live) setState({ site, read: { phase: "error", error: asError(error) } });
      },
    );
    return () => {
      live = false;
    };
  }, [site]);
  const current: Read<About> = state.site === site ? state.read : { phase: "loading" };
  // The screen is drawn once the data has been read (or has failed), which is what browser tests wait on.
  useScreenReady(current.phase !== "loading");
  return current;
}

/** The command a visitor runs on their own machine, for the site in view; the question is a real recorded one when there is one. */
export function askCommand(a: About): string {
  const store = a.dataset.store ? ` --store stores/${a.dataset.store}` : "";
  const question = (a.recorded.question ?? PLACEHOLDER_QUESTION).replace(/"/g, '\\"');
  return `uv run barid agent ask${store} "${question}"`;
}

