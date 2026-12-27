// UAT scenarios from each project's uat.yaml: answer as a user, then check what is shown
// and what the calculations hold.
import { expect, test } from "@playwright/test";
import { answer, isVisible, projects, questionnaires, render, responseValues } from "./lib.mjs";

for (const project of projects()) {
  const byName = Object.fromEntries(questionnaires(project).map((q) => [q.name, q]));
  test.describe(project.name, () => {
    for (const scenario of project.scenarios || []) {
      test(scenario.name, async ({ page }) => {
        const q = byName[scenario.questionnaire];
        expect(q, `no Questionnaire named ${scenario.questionnaire}`).toBeTruthy();
        const errors = await render(page, q);
        for (const [linkId, value] of Object.entries(scenario.answers || {})) {
          await answer(page, q, linkId, value);
        }
        const expected = scenario.expect || {};
        for (const linkId of expected.visible || []) {
          expect.soft(await isVisible(page, linkId), `${linkId} should be shown`).toBe(true);
        }
        for (const linkId of expected.hidden || []) {
          expect.soft(await isVisible(page, linkId), `${linkId} should be hidden`).toBe(false);
        }
        if (expected.values) {
          const values = await responseValues(page);
          for (const [linkId, value] of Object.entries(expected.values)) {
            expect.soft(values[linkId], `value of ${linkId}`).toEqual(value);
          }
        }
        expect(errors, errors.join("\n")).toEqual([]);
      });
    }
  });
}
