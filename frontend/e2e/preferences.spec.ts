import { expect, test } from "@playwright/test";

test("preferences are saved and still there after a reload", async ({ page }) => {
  await page.goto("/preferences");
  await page.getByLabel("Strategy").fill("Avoid hits; keep the defence solid");
  await page.getByLabel(/Play it safe/).check();
  await page.getByLabel("Player", { exact: true }).fill("P67 (");
  const option = await page.locator("#prefs-players option").evaluateAll((os) =>
    os.map((o) => (o as HTMLOptionElement).value).find((v) => v.startsWith("P67 (")),
  );
  await page.getByLabel("Player", { exact: true }).fill(option ?? "");
  await page.getByRole("button", { name: "Add bet" }).click();
  await page.getByLabel("Max Hits per Gameweek").fill("0");
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();

  await page.reload();
  await expect(page.getByLabel("Strategy")).toHaveValue("Avoid hits; keep the defence solid");
  await expect(page.getByLabel(/Play it safe/)).toBeChecked();
  await expect(page.getByText(/Lock P67/)).toBeVisible();
  await expect(page.getByLabel("Max Hits per Gameweek")).toHaveValue("0");
  await expect(page.getByRole("button", { name: "Run now" })).toBeEnabled();
});
