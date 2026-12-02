/** The words on Settings. Anything that is a fact about the data is read from the bundle, not written here. */

export const SETTINGS_INTRO = "Kept in this browser only. Nothing here changes Barid’s data or what other people see.";

export const PRICES = {
  title: "Prices and units",
  lead: "Electricity in kWh leads every figure. Money is small and comes second.",
  pegHint: (peg: number) => `The Qatari riyal is pegged to the US dollar: ${String(peg)} riyals to one dollar. Amounts convert at that fixed rate.`,
  /** After the default rate and its source. */
  rateHint: "If your bill differs, enter yours.",
  /** What the money is, in one line: the arithmetic is on Help. */
  moneyIs: "Money values the electricity the cooling plant no longer uses. It is not a district-cooling bill.",
} as const;

export const LIVE = {
  title: "Live answers and keys",
  lead: "This page never asks for a key and never calls a model.",
  recordedIntro: "The answers in Ask Barid are recordings of live sessions.",
  noneRecorded: "No answers are recorded for this site yet, so Ask Barid has nothing to replay here.",
  askLive: "To ask a live question, run it on your own machine, from a copy of the repository, with your own key in your own shell.",
  login: "Log in with claude auth login, or set ANTHROPIC_API_KEY in that shell.",
  paid: "Each live question is paid by you, to the model provider. The option --budget caps one session.",
  guide: "docs/agent.md",
} as const;

export const SOURCES = {
  title: "Data sources",
  lead: "What this site’s data is, where it comes from and what it may be used for.",
} as const;

export const DECISIONS = {
  title: "Your decisions",
  lead: "What you approved or dismissed in this browser. Barid's data keeps none of it.",
} as const;

export const APPEARANCE = {
  title: "Appearance",
  lead: "Dark is the default; light suits a bright room or a printout.",
} as const;

/** The plain names of the counts worth showing, in order, for the labels the data holds. */
export const COUNT_WORDS: readonly { label: string; one: string; many: string }[] = [
  { label: "Building", one: "building", many: "buildings" },
  { label: "GuestRoom", one: "guest room", many: "guest rooms" },
  { label: "Room", one: "room", many: "rooms" },
  { label: "Meter", one: "meter", many: "meters" },
  { label: "Rule", one: "detection rule", many: "detection rules" },
  { label: "Fault", one: "fault", many: "faults" },
  { label: "InboxItem", one: "card", many: "cards" },
];
