import { expect, test } from "@playwright/test";

import { PASSWORD } from "./helpers";

test("first run creates the administrator", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Create the administrator" })).toBeVisible();
  await page.getByLabel("Username").fill("admin");
  await page.getByLabel("Your name").fill("Ada Admin");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Datasets", exact: true })).toBeVisible();
});
