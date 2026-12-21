import path from "node:path";

import { expect, type Page } from "@playwright/test";

export const PASSWORD = "correct-horse-1";

export async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("Username").fill("admin");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Datasets", exact: true })).toBeVisible();
}

/** The page body must never scroll sideways; wide content scrolls in its own container. */
export async function expectNoSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
}

/** Upload one of the sample files and wait until it is ready, confirming the review when there is one. */
export async function importSample(page: Page, file: string, name: string) {
  await page.goto("/datasets");
  await page
    .getByLabel("Choose a file to upload")
    .setInputFiles(path.join(import.meta.dirname, "../../sample-data", file));
  await page.getByRole("link", { name, exact: true }).click();
  const confirm = page.getByRole("button", { name: "Confirm import" });
  const columns = page.getByRole("heading", { name: "Columns" });
  await expect(confirm.or(columns)).toBeVisible({ timeout: 90_000 });
  if (!(await columns.isVisible())) await confirm.click();
  await expect(columns).toBeVisible({ timeout: 90_000 });
}

/** Open a sample dataset on a new, empty analysis. Imports it the first time. */
export async function openAsk(page: Page, file = "sales_2025.xlsx", name = "sales 2025") {
  const link = page.getByRole("link", { name, exact: true });
  await expect(page.getByText(/dataset|Drop/i).first()).toBeVisible();
  await page.waitForLoadState("networkidle");
  if (await link.count()) await link.click();
  else await importSample(page, file, name);
  await page.getByRole("link", { name: "Ask", exact: true }).click();
  await page.waitForURL(/ask\/(\d+|new)/);
  const id = /datasets\/(\d+)/.exec(page.url())![1];
  await page.goto(`/datasets/${id}/ask/new`);
  await expect(page.getByRole("heading", { name: `Ask about ${name}` }).last()).toBeVisible();
}

/** Go to a page of the open dataset. On a phone some of them are behind "More". */
export async function openTab(page: Page, name: string) {
  const link = page.getByRole("link", { name, exact: true });
  const more = page.getByRole("button", { name: "More", exact: true });
  await expect(link.or(more).first()).toBeVisible();
  if (!(await link.isVisible())) await more.click();
  await link.click();
}
