import path from "node:path";

import { expect, test } from "@playwright/test";

import { expectNoSidewaysScroll, importSample, login } from "./helpers";

test("review a messy workbook, correct it and browse the data", async ({ page }) => {
  await login(page);
  await page
    .getByLabel("Choose a file to upload")
    .setInputFiles(path.join(import.meta.dirname, "../../sample-data/expenses.xlsx"));
  await page.getByRole("link", { name: "expenses" }).click();
  await expect(page.getByRole("heading", { name: "Review expenses" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Title, not imported:")).toBeVisible();
  await expect(page.getByText("Totals, not imported:")).toBeVisible();
  await expectNoSidewaysScroll(page);

  await page.getByRole("button", { name: "Exclude column Tax Rate" }).click();
  await expect(page.getByRole("button", { name: "Include column Tax Rate" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Confirm import" }).click();
  await expect(page.getByRole("heading", { name: "Columns" })).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByText("Not imported: Tax Rate")).toBeVisible();
  await page.getByRole("button", { name: "Amount", exact: true }).click();
  await expect(page.getByRole("columnheader", { name: "Amount" })).toHaveAttribute("aria-sort", "ascending");
  await page.getByLabel("Text to find").fill("travle");
  await page.getByRole("button", { name: "Filter rows" }).click();
  await expect(page.getByText("with “travle”")).toBeVisible();
  await expectNoSidewaysScroll(page);

  await page.goto("/datasets");
  await page.getByRole("button", { name: "Delete expenses" }).click();
  await page.getByRole("button", { name: "Delete dataset" }).click();
  await expect(page.getByRole("link", { name: "expenses" })).toHaveCount(0);
});

test("a two-sheet workbook shows both tables", async ({ page }, info) => {
  await login(page);
  if (info.project.name === "desktop") await importSample(page, "hr.xlsx", "hr");
  else await page.getByRole("link", { name: "hr", exact: true }).click();
  await page.getByRole("tab", { name: /Departments/ }).click();
  await expect(page.getByRole("heading", { name: "Annual Budget" })).toBeVisible();
});
