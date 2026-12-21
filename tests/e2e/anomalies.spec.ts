import { expect, test } from "@playwright/test";

import { expectNoSidewaysScroll, login, openAsk } from "./helpers";

test("anomalies are found after import, can be reviewed and asked about", async ({ page }, info) => {
  const shot = (name: string) =>
    page.screenshot({
      path: `test-results/${name}-${info.project.name}.png`,
      fullPage: true,
    });
  await login(page);
  await openAsk(page);

  // A question about anomalies is answered by the scan, with the points marked on the chart.
  await page.locator("#question").fill("Are there any anomalies in daily revenue?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const answer = page.getByRole("article", { name: "Are there any anomalies in daily revenue?" }).last();
  await expect(answer).toContainText("2025-08-14", { timeout: 60_000 });
  await expect(answer.locator(".recharts-reference-dot").first()).toBeVisible();
  await shot("anomaly-answer");
  await answer.getByRole("link", { name: "Review these findings" }).click();
  await expect(page.getByText("Only the findings of one scan are shown.")).toBeVisible();
  await page.getByRole("button", { name: "Show all" }).click();

  // The automatic scan after the import found the other kinds.
  await expect(page.getByText(/^Last scan/)).toBeVisible({ timeout: 90_000 });
  await page.getByLabel("Kind", { exact: true }).selectOption({ label: "Misspelled labels" });
  const findings = page.getByRole("list", { name: "Findings" });
  await expect(findings).toContainText("Nroth");
  await expect(findings).toHaveAttribute("aria-busy", "false");
  await page.getByLabel("Kind", { exact: true }).selectOption({ label: "Every kind" });
  await expectNoSidewaysScroll(page);
  await shot("anomalies");

  // Review one: the decision survives the next scan. Each project reviews another finding.
  const kind = info.project.name === "phone" ? "Unusual values" : "Unusual periods";
  await page.getByLabel("Kind", { exact: true }).selectOption({ label: kind });
  await expect(findings).toContainText(kind === "Unusual values" ? "Revenue in source row" : "Total");
  await expect(findings).toHaveAttribute("aria-busy", "false");
  const first = findings.getByRole("link").first();
  const text = (await first.textContent())!;
  await first.click();
  await expect(page.getByRole("region", { name: "Chart" }).locator("[data-chart] svg").first()).toBeVisible();
  await expectNoSidewaysScroll(page);
  await shot("anomaly");
  await page.getByLabel("Note (optional)").fill("Checked with finance");
  await page.getByRole("button", { name: "Dismiss", exact: true }).click();
  await expect(page.getByText("Later scans will not raise it again.")).toBeVisible();
  await page.getByRole("link", { name: "All anomalies" }).click();
  await expect(page.getByLabel("Kind", { exact: true })).not.toHaveValue("");
  await expect(findings.getByText(text)).toHaveCount(0);

  await page.getByRole("button", { name: "Run scan" }).click();
  await shot("scan-form");
  await page.getByRole("button", { name: "Start scan" }).click();
  await expect(page.getByText("Scanning the data.")).toBeVisible();
  await expect(page.getByText("Scanning the data.")).toHaveCount(0, {
    timeout: 90_000,
  });
  await expect(findings.getByText(text)).toHaveCount(0);
  await page.getByLabel("Status", { exact: true }).selectOption({ label: "Dismissed" });
  await expect(findings).toContainText("Checked with finance");

  await findings.getByRole("link", { name: text }).click();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByRole("button", { name: "Acknowledge" })).toBeVisible();
  await page.getByRole("link", { name: "Ask about this" }).click();
  await expect(page.locator("#question")).toHaveValue(/(quantity|revenue) in sales/);
});
