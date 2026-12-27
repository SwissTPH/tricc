// Helpers shared by the UAT specs: the build index, the exported Questionnaires, and
// driving an LHC-Forms page the way a user would (type, pick, read back).
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const outDir = resolve(fileURLToPath(new URL(".", import.meta.url)), "../../.out");

export function projects() {
  const index = join(outDir, "index.json");
  if (!existsSync(index)) return [];
  return Object.entries(JSON.parse(readFileSync(index, "utf8"))).map(([name, p]) => ({ name, ...p }));
}

export function questionnaires(project) {
  const dir = join(outDir, project.package, "questionnaire");
  if (!existsSync(dir)) return [];
  return readdirSync(dir)
    .filter((f) => f.endsWith(".json"))
    .sort()
    .map((f) => JSON.parse(readFileSync(join(dir, f), "utf8")));
}

export function findItem(items, linkId) {
  for (const item of items || []) {
    if (item.linkId === linkId) return item;
    const nested = findItem(item.item, linkId);
    if (nested) return nested;
  }
  return null;
}

/** Open the page and render ``questionnaire``; returns the page errors seen so far (live array). */
export async function render(page, questionnaire) {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/index.html");
  await page.waitForFunction(() => window.LForms?.Util?.addFormToPage);
  await page.evaluate(async (q) => {
    await window.LForms.Util.addFormToPage(q, document.getElementById("form"), { prepopulate: false });
  }, questionnaire);
  await page.waitForFunction(() => document.getElementById("form").children.length > 0);
  return errors;
}

const itemBox = (page, linkId) => page.locator(`[id^="item-${linkId}/"]`);

export async function isVisible(page, linkId) {
  return (await itemBox(page, linkId).count()) > 0;
}

/** Answer like a user: type a number or text, or click the option with that code. */
export async function answer(page, questionnaire, linkId, value) {
  const item = findItem(questionnaire.item, linkId);
  if (!item) throw new Error(`${linkId} is not in ${questionnaire.name}`);
  const box = itemBox(page, linkId).first();
  await box.waitFor({ timeout: 5000 }).catch(() => {
    throw new Error(`${linkId} is not shown, so it cannot be answered`);
  });
  if (item.type === "boolean") {
    // LHC-Forms renders a boolean as Yes / No / Not Answered radios
    await box.getByRole("radio", { name: value ? "Yes" : "No", exact: true }).first().click();
  } else if (["choice", "open-choice", "coding"].includes(item.type)) {
    const code = String(value);
    const option = box.locator(`[id$="||${code}"]`);
    if ((await option.count()) > 0) await option.first().click();
    else await box.locator("input").first().fill(code);
  } else {
    await box.locator("input, textarea").first().fill(String(value));
  }
  await box.locator("input, textarea").first().press("Tab");
}

/** Answers of every item in the response, including hidden calculated ones. */
export async function responseValues(page) {
  return page.evaluate(() => {
    const qr = window.LForms.Util.getFormFHIRData("QuestionnaireResponse", "R4", document.getElementById("form"));
    const values = {};
    const walk = (items) => {
      for (const it of items || []) {
        const answers = (it.answer || []).map((a) => {
          const key = Object.keys(a).find((k) => k.startsWith("value"));
          const v = key ? a[key] : undefined;
          return v && typeof v === "object" ? (v.code ?? v.value ?? v) : v;
        });
        if (answers.length) values[it.linkId] = answers.length === 1 ? answers[0] : answers;
        walk(it.item);
        for (const a of it.answer || []) walk(a.item);
      }
    };
    walk(qr.item);
    return values;
  });
}
