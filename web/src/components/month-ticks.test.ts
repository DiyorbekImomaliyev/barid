import { describe, expect, it } from "vitest";

import { monthsIn } from "./month-ticks";

const months = (from: string, to: string) => monthsIn(new Date(from), new Date(to)).map((d) => d.toISOString().slice(0, 7));

describe("the savings chart's month ticks", () => {
  it("names each month that starts inside the span", () => {
    expect(months("2026-01-04T00:00:00Z", "2026-04-20T00:00:00Z")).toEqual(["2026-02", "2026-03", "2026-04"]);
  });

  it("leaves out a month that starts at the right edge, where the lines are labelled", () => {
    expect(months("2025-01-12T00:00:00Z", "2026-01-03T00:00:00Z").at(-1)).toBe("2025-12");
    expect(months("2026-01-04T00:00:00Z", "2026-11-01T00:00:00Z").at(-1)).toBe("2026-10");
  });
});
