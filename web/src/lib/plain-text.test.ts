import { describe, expect, it } from "vitest";

import { plain } from "./plain-text";

describe("plain", () => {
  it("drops markdown backticks and says M&V in full", () => {
    expect(plain("The `verified` saving, from M&V on I1.")).toBe("The verified saving, from measurement and verification on I1.");
  });
  it("leaves other text alone", () => {
    expect(plain("A  b")).toBe("A  b");
  });
});
