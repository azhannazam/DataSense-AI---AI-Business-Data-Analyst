import { expect, test } from "@playwright/test";

import { expectNoSidewaysScroll, login, PASSWORD } from "./helpers";

test("log in, upload a file and see it listed", async ({ page }, info) => {
  await login(page);
  const name = `m1_${info.project.name}`;
  await page.getByLabel("Choose a file to upload").setInputFiles({
    name: `${name}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from(`region,revenue,${name}\nNorth,10,1\nSouth,20,2\n`),
  });
  await expect(page.getByRole("heading", { name: name.replace("_", " ") })).toBeVisible();
  await expectNoSidewaysScroll(page);
  await page.getByRole("button", { name: `Delete ${name.replace("_", " ")}` }).click();
  await page.getByRole("button", { name: "Delete dataset" }).click();
  await expect(page.getByRole("heading", { name: name.replace("_", " ") })).toHaveCount(0);
});

test("a wrong file type is refused with a useful message", async ({ page }) => {
  await login(page);
  await page.getByLabel("Choose a file to upload").setInputFiles({
    name: "notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("x"),
  });
  await expect(page.getByRole("alert")).toContainText(".xlsx");
});

test("sign out protects pages", async ({ page }) => {
  await login(page);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  expect(PASSWORD.length).toBeGreaterThanOrEqual(10);
});
