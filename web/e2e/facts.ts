import type { Page } from "@playwright/test";

/** What one rendered screen says: every tagged figure, every finding headline, and the words a person reads. */
export interface Snapshot {
  page: string;
  facts: [key: string, text: string][];
  headlines: { id: string; fact: string; frame: string; basis: string; kwh: string | null; qar: string | null; text: string }[];
  bases: [key: string, basis: string][];
  words: string;
}

/** The electricity rate the data states, QAR per kWh. */
const TARIFF = 0.13;

/** Words that must not reach a person: internal, retired or unexplained. */
const BANNED = [/\bthe store\b/i, /\bstore's\b/i, /plant electricity/i, /\bsetback\b/i, /a year if fixed/i, /\bNo term\b/, /\billustrative\b/i, /\bstandby\b/i, /\bslipping\b/i, /look-ahead/i];

/** A headline names exactly one period. */
const PERIODS = [/\ba year\b/, /\bthis year\b/, /\bover (the )?\d+ [\w-]+ days\b/, /\bwhile it ran\b/];

/** Read the facts off the open page. */
export async function collect(page: Page, name: string): Promise<Snapshot> {
  return page.evaluate((label) => {
    const text = (e: Element | null) => (e?.textContent ?? "").trim();
    const quotes = [...document.querySelectorAll("[data-agent-text]")];
    quotes.forEach((q) => q.setAttribute("hidden", ""));
    const words = [
      document.body.innerText,
      ...[...document.querySelectorAll("[aria-label],[title]")].map((e) => `${e.getAttribute("aria-label") ?? ""} ${e.getAttribute("title") ?? ""}`),
    ].join("\n");
    quotes.forEach((q) => q.removeAttribute("hidden"));
    return {
      page: label,
      facts: [...document.querySelectorAll("[data-fact]")].map((e) => [e.getAttribute("data-fact") ?? "", text(e)] as [string, string]),
      headlines: [...document.querySelectorAll("[data-headline]")].map((e) => ({
        id: e.getAttribute("data-headline") ?? "",
        fact: e.getAttribute("data-headline-fact") ?? "",
        frame: text(e.querySelector("[data-headline-frame]")),
        basis: e.querySelector("[data-basis]")?.getAttribute("data-basis") ?? "",
        kwh: e.getAttribute("data-headline-kwh"),
        qar: e.getAttribute("data-headline-qar"),
        text: text(e),
      })),
      bases: [...document.querySelectorAll("[data-basis-of]")].map((e) => [e.getAttribute("data-basis-of") ?? "", e.getAttribute("data-basis") ?? ""] as [string, string]),
      words,
    };
  }, name);
}

const group = <T>(rows: [string, T, string][]) => {
  const m = new Map<string, Map<T, string[]>>();
  for (const [k, v, p] of rows) {
    const byValue = m.get(k) ?? new Map<T, string[]>();
    byValue.set(v, [...(byValue.get(v) ?? []), p]);
    m.set(k, byValue);
  }
  return m;
};

const describe = <T>(m: Map<T, string[]>) => [...m].map(([v, ps]) => `"${String(v)}" on ${[...new Set(ps)].join(", ")}`).join(" | ");

/** Every way the screens disagree. An empty list means they agree. */
export function disagreements(snapshots: Snapshot[]): string[] {
  const problems: string[] = [];

  for (const [key, values] of group(snapshots.flatMap((s) => s.facts.map(([k, v]) => [k, v, s.page] as [string, string, string])))) {
    if (values.size > 1) problems.push(`MISMATCH ${key}: ${describe(values)}`);
  }

  for (const [id, values] of group(snapshots.flatMap((s) => s.headlines.map((h) => [h.id, `${h.fact} | ${h.frame} | ${h.basis}`, s.page] as [string, string, string])))) {
    if (values.size > 1) problems.push(`HEADLINE ${id}: ${describe(values)}`);
  }

  for (const [key, values] of group(snapshots.flatMap((s) => s.bases.map(([k, b]) => [k, b, s.page] as [string, string, string])))) {
    if (values.size > 1) problems.push(`BASIS ${key}: ${describe(values)}`);
  }

  for (const s of snapshots) {
    for (const h of s.headlines) {
      const periods = PERIODS.filter((r) => r.test(h.frame)).length;
      if (periods !== 1) problems.push(`PERIOD ${h.id} on ${s.page}: "${h.frame}" names ${String(periods)} periods`);
      if (!/\d[\s]kWh/.test(h.text)) problems.push(`KWH ${h.id} on ${s.page}: the headline is not in kWh ("${h.text}")`);
      if ((h.text.match(/\$\d|QAR\s?\d/g) ?? []).length > 1) problems.push(`MONEY ${h.id} on ${s.page}: money shows more than once in one figure`);
      if (h.qar !== null && h.kwh !== null && Math.abs(Number(h.qar) - Number(h.kwh) * TARIFF) > Math.max(1, Number(h.qar) * 0.01)) {
        problems.push(`MONEY ${h.id} on ${s.page}: QAR ${h.qar} is not ${h.kwh} kWh times ${String(TARIFF)}`);
      }
    }
    for (const r of BANNED) if (r.test(s.words)) problems.push(`WORD ${String(r)} on ${s.page}`);
  }
  return problems;
}
