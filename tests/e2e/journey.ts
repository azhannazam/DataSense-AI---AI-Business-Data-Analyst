import path from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { expectNoSidewaysScroll, openAsk, openTab, PASSWORD } from "./helpers";

const shots = path.join(import.meta.dirname, "../../docs/screenshots");
const MODEL = 20 * 60_000; // a computer without a graphics card needs minutes

async function ask(page: Page, text: string) {
  await page.locator("#question").fill(text);
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const answer = page.getByRole("article", { name: text, exact: true });
  await expect(answer.getByRole("button", { name: "Pin", exact: true })).toBeVisible({ timeout: MODEL });
  console.log(
    text,
    "->",
    await answer.getByRole("region", { name: "Summary" }).innerText(),
    "|",
    await answer.getByText(/answered in/).innerText(),
  );
  return answer;
}

test("a new user's journey with the real model", async ({ page }) => {
  const foreign: string[] = [];
  const home = new URL(test.info().project.use.baseURL!).host;
  page.on("request", (r) => {
    if (r.url().startsWith("http") && new URL(r.url()).host !== home) foreign.push(r.url());
  });
  const shot = async (name: string) => {
    await expect(page.getByText("Pinned to the dashboard")).toHaveCount(0); // fast answers show two at once
    await page.waitForTimeout(700); // charts on the dashboard start to refresh a moment after they appear
    await expect(page.locator("[aria-busy=true]")).toHaveCount(0); // a chart that refreshes is faded
    await expect(page.getByText("Checking…")).toHaveCount(0);
    await page.mouse.move(0, 0);
    await page.screenshot({ path: path.join(shots, `${name}.png`) });
  };
  const password = process.env.JOURNEY_PASSWORD ?? PASSWORD;

  await page.goto("/");
  await page.getByLabel("Username").fill("admin");
  await page.getByLabel("Your name").fill("Demo Analyst");
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Create account" }).click();

  await openAsk(page);
  await openTab(page, "Overview");
  await expect(page.getByRole("heading", { name: "Columns" })).toBeVisible();
  await shot("overview");
  await openTab(page, "Ask");

  const regions = await ask(page, "Show the total revenue by region last quarter.");
  // The figures were computed from the workbook independently of the app.
  for (const value of ["8,252,478.62", "7,499,816.35", "5,805,687.41", "4,938,012.24"])
    await expect(regions).toContainText(value);
  await regions.locator("summary").click();
  await page.setViewportSize({ width: 1366, height: 1300 });
  await regions.evaluate((card) => card.scrollIntoView({ block: "start" }));
  await shot("ask");
  await page.setViewportSize({ width: 1366, height: 900 });
  await regions.getByRole("button", { name: "Pin", exact: true }).click();
  await expect(regions.getByRole("link", { name: "On dashboard" })).toBeVisible();

  const months = await ask(page, "Show monthly revenue as a trend.");
  await months.getByRole("button", { name: "Pin", exact: true }).click();
  await expect(months.getByRole("link", { name: "On dashboard" })).toBeVisible();

  await openTab(page, "Dashboard");
  await expect(page.locator("[data-chart] svg.recharts-surface")).toHaveCount(2);
  await shot("dashboard");

  await openTab(page, "Anomalies");
  await expect(page.getByText(/^Last scan/)).toBeVisible({ timeout: 180_000 });
  await shot("anomalies");
  await page.getByLabel("Kind", { exact: true }).selectOption({ label: "Unusual periods" });
  const findings = page.getByRole("list", { name: "Findings" });
  await expect(findings).toHaveAttribute("aria-busy", "false");
  await findings.getByRole("link").first().click();
  await expect(page.locator("[data-chart] svg.recharts-surface").first()).toBeVisible();
  await shot("anomaly");

  await page.setViewportSize({ width: 390, height: 844 });
  await openTab(page, "Ask");
  await expect(page.getByRole("article").last()).toBeVisible();
  await page.getByRole("article").first().scrollIntoViewIfNeeded();
  await expectNoSidewaysScroll(page);
  await shot("phone-ask");
  await openTab(page, "Dashboard");
  await expect(page.locator("[data-chart] svg.recharts-surface").first()).toBeVisible();
  await expectNoSidewaysScroll(page);
  await shot("phone-dashboard");
  expect(foreign).toEqual([]);
});
