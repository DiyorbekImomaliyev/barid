import type { F, Facts } from "@/data/facts";

/**
 * The agent's stored text in plain words. The stored text never changes;
 * this is a second rendering of it. Numbers Barid also computes are swapped for Barid's own facts, so the
 * screen shows one number per quantity. Numbers only the agent computed stay as written.
 */
export type Part = { text: string } | { fact: F } | { entity: string };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Phrases first, single words last, so a phrase is never half-replaced. */
const WORDS: [RegExp, string | ((...m: string[]) => string)][] = [
  [/Open overcooling faults sit on/g, "Alarms for cooling empty rooms are open on"],
  [/Overcooling faults are open on/g, "Alarms for cooling empty rooms are open on"],
  [
    /open faults for being overcooled with nothing scheduled, and for being too cold/g,
    "open alarms for being cooled with nothing scheduled, and for being below target",
  ],
  [/keep cooling zones that are timetabled in term but empty now/g, "keep cooling room groups that have classes in term but are empty now"],
  [/all their rooms are timetabled in term/g, "all their rooms have classes in term"],
  [/follows a break schedule of (\d\d:\d\d)-(\d\d:\d\d)/g, "runs from $1 to $2 on break days"],
  // A timetable id reads as its name ("its laboratory timetable"), never "QA-DOH-ENG:SCHEDULE:laboratory".
  [/\b([a-z_]+) schedule QA-DOH-[A-Z]+:SCHEDULE:\1\b/g, "$1 timetable"],
  [/\bschedule QA-DOH-[A-Z]+:SCHEDULE:([a-z_]+)/g, (_m: string, name: string) => `the ${name.replace(/_/g, " ")} timetable`],
  [/(\d\d:\d\d)-(\d\d:\d\d)/g, "$1 to $2"],
  [/have racked up about/g, "had about"],
  [/overcooled hours/g, "hours cooled with nothing scheduled"],
  [/\bis also too cold\b/g, "is also below target"],
  [/\btoo cold\b/g, "below target"],
  [/\bweekly meetings\b/g, "weekly classes"],
  [/\bis 0 kWh_th\b/g, "is zero"],
  [/\bkWh_th\b/g, "kWh of cooling"],
  [/\bAHUs\b/g, "air units"],
  [/\bzones\b/g, "room groups"],
  [/\bzone\b/g, "room group"],
  [/\(LH-R(\d+) to LH-R(\d+)\)/g, "(rooms $1 to $2)"],
  [/\b(\d{4})-(\d{2})-(\d{2})\b/g, (_m: string, _y: string, mo: string, d: string) => `${String(Number(d))} ${MONTHS[Number(mo) - 1] ?? ""}`],
];

/** Sentences that restate numbers Barid computes itself: the agent's rounding gives way to Barid's facts (⟦key⟧). */
function sentences(facts: Facts): [RegExp, string, Record<string, F>][] {
  const lh = facts.lh;
  return [
    [
      /The building used about \d+ kWh a day on closed days, against \d+ to \d+ kWh on break days\./,
      "On a closed day the building used about ⟦a⟧ kWh of cooling; on the break days, ⟦r⟧, it used ⟦lo⟧ to ⟦hi⟧ kWh of cooling a day.",
      { a: lh.closedDay, r: lh.range, lo: lh.breakLow, hi: lh.breakHigh },
    ],
  ];
}

const ENTITY = /\b((?:LH|LIB|ENG|ADM)-(?:AHU-\d|L\d-Z\d(?:-VAV)?)|ETS-(?:LH|LIB|ENG|ADM)|DCP-1)\b/g;

export function plainParts(text: string, facts: Facts): Part[] {
  let s = text;
  const slots: Record<string, F> = {};
  let n = 0;
  for (const [re, out, map] of sentences(facts)) {
    s = s.replace(re, () =>
      out.replace(/⟦(\w+)⟧/g, (_m, k: string) => {
        const f = map[k];
        if (!f) return "";
        const id = `s${String(n++)}`;
        slots[id] = f;
        return `⟦${id}⟧`;
      }),
    );
  }
  for (const [re, out] of WORDS) s = typeof out === "string" ? s.replace(re, out) : s.replace(re, out);
  const parts: Part[] = [];
  for (const [i, chunk] of s.split(/⟦(s\d+)⟧/).entries()) {
    if (i % 2 === 1) {
      const f = slots[chunk];
      if (f) parts.push({ fact: f });
      continue;
    }
    for (const [j, piece] of chunk.split(ENTITY).entries()) {
      if (!piece) continue;
      parts.push(j % 2 === 1 ? { entity: piece } : { text: piece });
    }
  }
  return parts;
}
