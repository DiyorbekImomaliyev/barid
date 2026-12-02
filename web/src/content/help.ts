import type { GlossaryTerm } from "@/data/glossary";

/** The words on Help. Figures and sources on the page are read from the bundle, not written here. */

export type Where = "both" | "campus" | "hotel";

/** One line of "Simulated or measured": what it is, what kind of thing it is, and how it was made. */
export interface Kind {
  what: string;
  kind: "Simulated" | "Computed" | "Measured in the simulation" | "Recorded";
  how: string;
}

export const KINDS: readonly Kind[] = [
  { what: "Buildings, equipment, meters and their readings", kind: "Simulated", how: "A model of the site, run on real Doha weather. No real meter was read." },
  { what: "Faults", kind: "Simulated", how: "Planted in the simulation on purpose, so each one has a known answer." },
  { what: "Findings and cards", kind: "Computed", how: "Barid’s detection rules read the simulated readings. Each finding cites the queries it ran." },
  { what: "Estimates", kind: "Computed", how: "A projection of what a fault may cost over a year, with a range. It is not yet counted on a meter." },
  {
    what: "Savings marked measured or verified",
    kind: "Measured in the simulation",
    how: "Counted on a simulated meter against a baseline, with a likely range. No real building saved energy.",
  },
  { what: "Money and CO₂", kind: "Computed", how: "From kWh of electricity, with the factors under “How the figures are counted”." },
  { what: "Answers in Ask Barid", kind: "Recorded", how: "Sessions an AI agent ran earlier on this data. The page calls no model." },
];

/** Under the table: what the two words mean here, and, where nothing is measured, that. */
export const MEASURED_WORDS = {
  measured: "Measured: counted on a simulated meter against a baseline, not projected.",
  verified: "Verified: a measured saving whose likely range is above zero, on a baseline that passes ASHRAE Guideline 14.",
  nothing: "Nothing is measured on this site yet: no fix has been applied and counted.",
} as const;

export const FIGURES = {
  lead: "Each step has one factor. Its value and source are read from Barid’s data.",
  steps: [
    { key: "plant", step: "Cooling to electricity", what: "Electricity the cooling plant draws per ton of refrigeration", unit: "kW per ton" },
    { key: "tariff", step: "Electricity to money", what: "The price of that electricity", unit: "per kWh" },
    { key: "grid", step: "Electricity to CO₂", what: "CO₂ the grid emits per kWh", unit: "kg per kWh" },
  ],
  notStated: "Not stated in this site’s data.",
  fromCards: "Worked back from the cards’ own figures.",
  money: "The money values the electricity the cooling plant no longer uses. It is not a district-cooling bill, which is charged per ton-hour and for contracted capacity.",
} as const;

/** A term of the glossary: one line, or the line the popovers already use. */
export interface Word {
  term: string;
  where: Where;
  line: string | { of: GlossaryTerm };
}

export const WORDS: readonly Word[] = [
  { term: "Finding", where: "both", line: "A fault Barid’s rules found in the data: where it is, since when and what it may cost." },
  { term: "Card", where: "both", line: "One finding, or findings with one cause: what is wrong, what it costs and what to do." },
  { term: "Needs you", where: "both", line: "The cards waiting for your decision: approve the work order, or dismiss with a reason." },
  { term: "Estimate", where: "both", line: { of: "estimate" } },
  { term: "Measured", where: "both", line: { of: "measured" } },
  { term: "Verified", where: "both", line: { of: "verified" } },
  { term: "Baseline", where: "both", line: "What the meter would have used without the fix, modelled from earlier days with the same weather and timetable." },
  { term: "Likely range", where: "both", line: { of: "likely range" } },
  { term: "Safety floor", where: "both", line: "A finding on a limit that protects people or the building carries this mark." },
  { term: "Note", where: "both", line: "A line you add to a finding in this browser: Expected, False alarm, Real fault or Note." },
  { term: "Work order", where: "both", line: { of: "work order" } },
  { term: "Ledger", where: "both", line: "Barid’s record of each finding, decision and measurement, kept so any of them can be checked later." },
  { term: "Show why", where: "both", line: "On a card: walks from the equipment to the affected rooms, one step at a time." },
  { term: "Show your work", where: "both", line: "In an Ask Barid answer: every query the recorded session ran, what it returned and what it cost." },
  { term: "Your copy", where: "both", line: "The copy of the data kept in this browser, where your decisions are applied. Reset returns it to Barid’s data." },
  { term: "Guideline 14", where: "campus", line: { of: "guideline 14" } },
  { term: "Closed day", where: "campus", line: { of: "closed day" } },
  { term: "Break day", where: "campus", line: { of: "break day" } },
  { term: "Timetable", where: "campus", line: { of: "timetable" } },
  { term: "Room group", where: "campus", line: { of: "room group" } },
  { term: "Air unit", where: "campus", line: { of: "air unit" } },
  { term: "Cooling station", where: "campus", line: { of: "cooling station" } },
  { term: "Cooling plant", where: "campus", line: { of: "cooling plant" } },
  {
    term: "Room state",
    where: "hotel",
    line: "Rented, rented with the guest out, arriving today, unrented or out of order: what the property system and the findings say about a room that hour.",
  },
];

export const KEYS: readonly (readonly [string, string])[] = [
  ["/", "Search"],
  ["G then H", "Home (Today, or Tonight at the hotel)"],
  ["G then E · C · S · A", "Explore · Charts · Savings · Audit"],
  ["?", "This page"],
  ["← →", "Previous and next step, in Show why and in the tour"],
  ["Space", "Pause or play Show why"],
  ["Esc", "Close a popover, stop Show why, end the tour"],
];
