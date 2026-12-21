import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { expectNoSidewaysScroll, login, openAsk, openTab } from "./helpers";

test("ask, read the result, check the SQL, edit it, export it and find it again", async ({ page }) => {
  await login(page);
  await openAsk(page);
  await expect(page.getByRole("button", { name: /last quarter/ })).toBeVisible();

  const box = page.getByRole("textbox", { name: "Your question" });
  await box.fill("What was total revenue by region last quarter?");
  await box.press("Enter");
  const card = page.getByRole("article", {
    name: "What was total revenue by region last quarter?",
  });
  await expect(card.getByRole("region", { name: "Result" })).toContainText("total_revenue");
  await expect(card.getByText("Last quarter means 2025-07-01 to 2025-09-30")).toBeVisible();
  await expectNoSidewaysScroll(page);

  await card.locator("summary").click();
  await expect(card.getByLabel("SQL", { exact: true })).toContainText("GROUP BY region");
  await card.getByRole("button", { name: "Edit and run" }).click();
  const editor = page.getByRole("textbox", { name: "SQL" });
  await editor.fill("DELETE FROM sales");
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Only read-only SELECT statements are allowed");
  await editor.fill("SELECT COUNT(*) AS orders FROM sales");
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(card.getByText("51,742").first()).toBeVisible();
  await expect(card.getByText("SQL (edited by you)")).toBeVisible();

  const download = page.waitForEvent("download");
  await card.getByRole("link", { name: "CSV" }).click();
  expect(readFileSync(await (await download).path(), "utf8")).toBe("﻿orders\r\n51742\r\n");

  await page.reload();
  await expect(card.getByText("51,742").first()).toBeVisible();
  await openTab(page, "History");
  await page.getByRole("searchbox", { name: "Search questions" }).fill("last quarter");
  await page
    .getByRole("link", {
      name: "What was total revenue by region last quarter?",
      exact: true,
    })
    .first()
    .click();
  await expect(card).toBeVisible();
});

test("clarification, refusal, repair and a large result", async ({ page }) => {
  await login(page);
  await openAsk(page);
  const box = page.locator("#question");
  const ask = async (text: string) => {
    await box.fill(text);
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    return page.getByRole("article", { name: text, exact: true });
  };

  // A clarifying question can be left unanswered.
  await ask("How were sales?");
  await page.getByRole("button", { name: "Ask something new instead" }).click();
  await expect(await ask("What is the weather?")).toContainText("no information about the weather");

  const asked = await ask("How were sales?");
  await expect(asked).toHaveCount(2); // the first one, left unanswered, has the same name
  await expect(page.getByRole("button", { name: "Ask something new instead" })).toBeVisible();
  const first = asked.last();
  await first.getByRole("button", { name: "revenue", exact: true }).click();
  const clarified = page.getByRole("article", {
    name: "How were sales? (I mean: revenue)",
  });
  await expect(clarified.getByRole("region", { name: "Chart" })).toBeVisible();

  await expect(await ask("Will the weather change?")).toContainText("no information about the weather");
  await expect(await ask("Delete all rows from North")).toContainText("only reads data");

  const repaired = await ask("Count orders with a wrong-name column");
  await expect(repaired.getByRole("region", { name: "Result" })).toBeVisible();
  await repaired.locator("summary").click();
  await expect(repaired).toContainText("UNKNOWN_COLUMN");

  const large = await ask("Show every order");
  await expect(large).toContainText("The result was cut off. Showing the first 10,000 rows");
  await large.getByRole("button", { name: "Next" }).click();
  await expect(large).toContainText("Page 2 of 20");
  await expectNoSidewaysScroll(page);

  const slow = await ask("Something slow");
  await slow.getByRole("button", { name: "Cancel" }).click();
  await expect(slow).toContainText("You cancelled this question");
});
