/**
 * Small defects recorded earlier, each held: the expected-use note names its rule in words, two decided cards with one
 * title are told apart, the list's order says what it is, and Explore's tab for the agent is named as its button is.
 */
import { expect, open, test } from "./fixtures";

const CLASSROOMS = "C-zone_overcooled_unscheduled:ENG-L1-Z1:20251221T0700";
/** Two cards with one title, the same fault on the same room group a season apart: the store ships the June one measured. */
const SAME_TITLE = { title: /Classrooms 107–109 cooled while empty/, open: "C-zone_overcooled_unscheduled:LH-L1-Z3:20240101T0700" };

test("the expected-use note names its rule in words, not by id", async ({ page }) => {
  await open(page, "/today?list=all");
  await page.locator(`article[data-card="${CLASSROOMS}"]`).getByRole("button", { name: /^More actions/ }).click();
  await page.getByRole("menuitem", { name: "Dismiss…" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("radio", { name: /Expected use/ }).check();
  await dialog.getByRole("button", { name: "Dismiss finding" }).click();
  const only = dialog.locator("[data-only-for]");
  await expect(only).toBeVisible();
  await expect(only).not.toContainText("zone_overcooled_unscheduled");
  await expect(only).not.toHaveText("");
});

test("two decided cards with one title are told apart by the day each began", async ({ page }) => {
  await open(page, `/findings/${encodeURIComponent(SAME_TITLE.open)}/review`);
  await page.getByRole("button", { name: /^Approve/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();
  await open(page, "/today?list=all");
  for (const more of await page.getByRole("button", { name: /^Show all \d+$/ }).all()) await more.click();
  const links = page.locator("li").getByRole("link", { name: SAME_TITLE.title });
  await expect(links).toHaveCount(2);
  const [a, b] = await links.allInnerTexts();
  expect(a).not.toBe(b);
});

test("Today's order says what it is, and Explore names the agent's tab as its button", async ({ page, isMobile }) => {
  await open(page, "/today");
  await expect(page.getByText("By severity", { exact: true })).toBeVisible();
  await expect(page.getByText("Most urgent first")).toHaveCount(0);
  // On a phone the panel is a drawer behind Details; the tab is the desktop's.
  if (isMobile) return;
  await open(page, "/explore");
  await expect(page.getByRole("tab", { name: "Ask Barid" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Questions" })).toHaveCount(0);
});
