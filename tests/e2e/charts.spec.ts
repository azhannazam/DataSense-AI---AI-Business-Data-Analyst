import { readFileSync, writeFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { expectNoSidewaysScroll, login, openAsk } from "./helpers";

test("charts follow the data, can be switched and saved as PNG", async ({ page }, info) => {
  await login(page);
  await openAsk(page);
  const ask = async (text: string) => {
    await page.locator("#question").fill(text);
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    return page.getByRole("article", { name: text, exact: true });
  };
  const regions = await ask("Total revenue by region last quarter");
  await expect(regions.getByRole("img", { name: /Total revenue by region/ })).toBeVisible();
  await expect(regions.locator(".recharts-bar-rectangle")).toHaveCount(5);
  await expect(regions.getByRole("region", { name: "Summary" })).toContainText("is highest at");
  await regions.getByRole("radio", { name: "Bars" }).click();
  await expect(regions.getByRole("radio", { name: "Bars" })).toBeChecked();
  await page.screenshot({
    path: `test-results/regions-${info.project.name}.png`,
  });

  const download = page.waitForEvent("download");
  await regions.getByRole("button", { name: "Download chart as PNG" }).click();
  const file = readFileSync(await (await download).path());
  expect(file.subarray(1, 4).toString()).toBe("PNG");
  expect(file.length).toBeGreaterThan(5_000);

  const trend = await ask("Show monthly revenue");
  await expect(trend.locator(".recharts-line-curve")).toBeVisible();
  await expect(trend).toContainText("Jan 2025");
  await trend.getByRole("radio", { name: "Table only" }).click();
  await expect(trend.locator(".recharts-line-curve")).toHaveCount(0);
  await trend.getByRole("radio", { name: "Line" }).click();
  await expect(trend.locator(".recharts-line-curve")).toBeVisible();
  await expectNoSidewaysScroll(page);

  // Several series: the saved image must be the chart with its legend, not a piece of either.
  const series = await ask("Revenue per month and region");
  await expect(series.getByRole("list", { name: "Legend" }).getByRole("listitem")).toHaveCount(6);
  await expect(series.locator(".recharts-line-curve").first()).toBeVisible();
  const shown = (await series.locator("[data-chart] svg.recharts-surface").boundingBox())!;
  const second = page.waitForEvent("download");
  await series.getByRole("button", { name: "Download chart as PNG" }).click();
  const image = readFileSync(await (await second).path());
  expect(image.readUInt32BE(16)).toBe(Math.round(shown.width * 2));
  expect(image.readUInt32BE(20)).toBeGreaterThan((shown.height + 60) * 2);
  writeFileSync(`test-results/series-saved-${info.project.name}.png`, image);
  await page.screenshot({ path: `test-results/series-${info.project.name}.png` });
  await page.screenshot({
    path: `test-results/trend-${info.project.name}.png`,
  });
});
