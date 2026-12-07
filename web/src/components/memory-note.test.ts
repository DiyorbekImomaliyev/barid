import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import type { CardNote, InboxCard } from "@/data/contract";
import type { AuditRow } from "@/data/fields/audit";

import type { MemoryActions } from "./decide";
import { historyOf, memoryOf, untilOf } from "@/data/fields/memory";

import { DecisionHistory, MemoryPanel } from "./memory-note";

const note = (over: Partial<CardNote> = {}): CardNote => ({
  id: "F-web-1234",
  kind: "expected",
  text: "Exams this week.",
  by_role: "facility-manager",
  scope: "unit",
  about: "ADM-AHU-1",
  recorded_at: "2026-12-01T09:00:00+03:00[Asia/Qatar]",
  valid_to: null,
  review_at: "2027-01-05",
  closed_reason: null,
  ...over,
});

const card = (over: Partial<InboxCard> = {}): InboxCard =>
  ({
    id: "C-x",
    state: "suppressed",
    title: "Air unit 1 cools on the weekend",
    flags: { suppressed_by: "F-web-1234", rank_lowered_by: null, conflict: false, review_due: false },
    notes: [note()],
    finding: { rule: "ahu_cooling_on_weekend" },
    ...over,
  }) as InboxCard;

const act: MemoryActions = { site: "qa-doh-campus", reopen: vi.fn(), keep: vi.fn(), renew: vi.fn(), confirm: vi.fn() };
const html = (c: InboxCard) => renderToStaticMarkup(createElement(MemoryPanel, { card: c, act }));
const row = (over: Partial<AuditRow>): AuditRow =>
  ({ seq: 1, verb: "approved", card: { id: "C-x", title: null, building: null }, by: "Facility manager", at: new Date("2026-12-01T06:00:00Z"), reason: null, event: { id: "E-1" }, ...over }) as AuditRow;

describe("a card kept quiet", () => {
  it("says who, when, why and until when, with Reopen, and never the note's id", () => {
    const out = html(card());
    expect(out).toContain("Kept quiet");
    expect(out).toContain("Facility manager");
    expect(out).toContain("1 Dec 2026");
    expect(out).toContain("“Exams this week.”");
    expect(out).toContain("Review on 5 Jan 2027");
    expect(out).toContain(">Reopen<");
    expect(out).toContain(">Real fault<");
    expect(out).not.toContain("F-web-1234");
  });

  it("says until when a note with an end ends", () => {
    expect(untilOf(note({ review_at: null, valid_to: "2027-01-03T12:00:00+03:00[Asia/Qatar]" }))).toBe("Until 3 Jan 2027");
    expect(untilOf(note({ review_at: null }))).toBeNull();
  });

  it("takes the note that keeps it quiet when two are in force, and skips a closed one", () => {
    const quiet = note({ id: "F-a", text: "Old", closed_reason: "superseded" });
    const kept = note({ id: "F-b", text: "Kept" });
    const memory = memoryOf(card({ notes: [quiet, kept], flags: { suppressed_by: "F-b", rank_lowered_by: null, conflict: false, review_due: false } }));
    expect(memory).toMatchObject({ kind: "quiet", note: { id: "F-b" } });
  });
});

describe("two notes that disagree", () => {
  const two = [note({ id: "F-a", text: "Expected use." }), note({ id: "F-b", kind: "confirm", by_role: "chief-engineer", text: "It is a real fault.", review_at: null, valid_to: "2027-01-10T00:00:00+03:00" })];
  const conflict = card({ state: "new", notes: two, flags: { suppressed_by: null, rank_lowered_by: null, conflict: true, review_due: false } });

  it("shows both notes with who, when and what each says, and a Keep for each", () => {
    const out = html(conflict);
    expect(out).toContain("Two notes disagree");
    expect(out).toContain("Facility manager");
    expect(out).toContain("Chief engineer");
    expect(out).toContain("“Expected use.”");
    expect(out).toContain("“It is a real fault.”");
    expect(out).toContain("Until 10 Jan 2027");
    expect(out.match(/>Keep</g)).toHaveLength(2);
    expect(out).toContain("Keep the note by Chief engineer");
    expect(out).not.toContain("F-a");
  });

  it("is a conflict only while two notes are in force", () => {
    expect(memoryOf(card({ ...conflict, notes: [note({ id: "F-a" })] }))).toBeNull();
  });
});

describe("a note due for review", () => {
  const due = card({ state: "new", flags: { suppressed_by: null, rank_lowered_by: null, conflict: false, review_due: true } });

  it("asks Still true? with a yes and a no", () => {
    const out = html(due);
    expect(out).toContain("Still true?");
    expect(out).toContain("Yes, keep quiet");
    expect(out).toContain("No, reopen");
    expect(out).toContain("“Exams this week.”");
    expect(out).toContain("Review on 5 Jan 2027");
  });

  it("offers no yes for a kind of note no command writes", () => {
    const out = html(card({ ...due, notes: [note({ kind: "false_alarm" })] }));
    expect(out).not.toContain("Yes, keep quiet");
    expect(out).toContain("No, reopen");
  });
});

describe("a card with nothing remembered", () => {
  it("draws nothing", () => {
    expect(html(card({ state: "new", notes: [], flags: { suppressed_by: null, rank_lowered_by: null, conflict: false, review_due: false } }))).toBe("");
  });
});

describe("a withdrawn decision", () => {
  const rows = [
    row({ seq: 9, verb: "withdrawn", by: "Energy manager", at: new Date("2026-12-01T06:05:00Z"), reason: "Approval undone in Barid.", event: { id: "E-9" } as AuditRow["event"] }),
    row({ seq: 8 }),
    row({ seq: 7, verb: "dismissed", event: { id: "E-7" } as AuditRow["event"] }),
    row({ seq: 6, card: { id: "C-other", title: null, building: null }, event: { id: "E-6" } as AuditRow["event"] }),
  ];

  it("keeps the approval and the withdrawal for the card, in order", () => {
    expect(historyOf(rows, "C-x").map((r) => r.verb)).toEqual(["Approved", "Withdrawn"]);
  });

  it("shows who and when of each, and why of the withdrawal", () => {
    const out = renderToStaticMarkup(createElement(DecisionHistory, { rows: historyOf(rows, "C-x") }));
    expect(out.indexOf("Approved")).toBeLessThan(out.indexOf("Withdrawn"));
    expect(out).toContain("Facility manager");
    expect(out).toContain("Energy manager");
    expect(out).toContain("1 Dec 2026, 09:00");
    expect(out).toContain("1 Dec 2026, 09:05");
    expect(out).toContain("“Approval undone in Barid.”");
  });
});
