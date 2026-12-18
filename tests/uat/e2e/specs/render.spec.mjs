// Every exported Questionnaire opens in an SDC renderer without a script error.
import { expect, test } from "@playwright/test";
import { projects, questionnaires, render } from "./lib.mjs";

for (const project of projects()) {
  test.describe(project.name, () => {
    test("built", () => expect(project.error ?? null).toBeNull());
    for (const q of questionnaires(project)) {
      test(`renders ${q.name}`, async ({ page }) => {
        const errors = await render(page, q);
        await page.waitForTimeout(500);
        expect(errors, errors.join("\n")).toEqual([]);
      });
    }
  });
}
