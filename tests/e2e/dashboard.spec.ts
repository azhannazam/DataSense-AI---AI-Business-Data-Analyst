import { expect, test } from "@playwright/test";

import { expectNoSidewaysScroll, login, openAsk, openTab } from "./helpers";

test("pin answers, arrange the dashboard, rate an answer", async ({ page }, info) => {
  await login(page);
  await openAsk(page);
  const ask = async (text: string) => {
    await page.locator("#question").fill(text);
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    const answer = page.getByRole("article", { name: text, exact: true });
    await expect(answer.getByRole("link", { name: "CSV" })).toBeVisible();
    return answer;
  };
  for (const text of ["Total revenue by region last quarter", "Show monthly revenue"]) {
    const answer = await ask(text);
    await answer.getByRole("button", { name: "Pin", exact: true }).click();
    await expect(answer.getByRole("link", { name: "On dashboard" })).toBeVisible();
  }
  const trend = page.getByRole("article", { name: "Show monthly revenue", exact: true });
  await trend.getByRole("button", { name: "Wrong", exact: true }).click();
  await page.getByLabel("Comment (optional)").fill("Returns are missing");
  await page.getByRole("button", { name: "Mark as wrong" }).click();
  await expect(trend.getByRole("button", { name: "Wrong", exact: true })).toHaveAttribute("aria-pressed", "true");

  await openTab(page, "Dashboard");
  const cards = page.getByRole("list", { name: "Pinned answers" }).getByRole("listitem");
  await expect(cards.filter({ hasText: "Total revenue by region" }).locator(".recharts-bar-rectangle")).toHaveCount(5);
  await expect(cards.filter({ hasText: "Revenue by month" }).locator(".recharts-line-curve")).toBeVisible();
  await expectNoSidewaysScroll(page);
  await page.screenshot({ path: `test-results/dashboard-${info.project.name}.png`, fullPage: true });

  await page.getByRole("button", { name: "Move Revenue by month earlier" }).click();
  await expect(cards.first()).toContainText("Revenue by month");
  await page.getByRole("button", { name: "Rename Revenue by month" }).click();
  await page.getByLabel("Title").fill("Sales trend");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(cards.first()).toContainText("Sales trend");
  await page.reload();
  await expect(cards.first()).toContainText("Sales trend");

  // Leaves the dashboard empty for the next browser size.
  await page.getByRole("button", { name: "Remove Sales trend" }).click();
  await expect(cards).toHaveCount(1);
  await page.getByRole("button", { name: /^Remove / }).click();
  await expect(page.getByRole("heading", { name: "Nothing pinned yet" })).toBeVisible();

  await openTab(page, "History");
  await expect(page.getByRole("img", { name: "Rated wrong" }).first()).toBeVisible();
});

test("an administrator runs an evaluation", async ({ page }, info) => {
  test.setTimeout(600_000);
  await login(page);
  await page.getByRole("link", { name: "Evaluation" }).click();
  await page.getByRole("tab", { name: "Safety" }).click();
  if (info.project.name === "desktop") {
    await page.getByRole("button", { name: "Start run" }).click();
    await expect(page.getByText("Safety is running.")).toBeVisible();
  }
  await expect(page.getByText("0 violations")).toBeVisible({ timeout: 540_000 });
  await expect(page.getByText("This run used the scripted test double.")).toBeVisible();
  await expectNoSidewaysScroll(page);
  await page.screenshot({ path: `test-results/evaluation-${info.project.name}.png`, fullPage: true });
});
