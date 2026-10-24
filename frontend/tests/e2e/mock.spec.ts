import { test, expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import fs from "node:fs";
const artifacts = "../docs/frontend/screenshots";
async function login(page: Page, profile = 0) {
  await page.goto("/login");
  await page.getByRole("radio").nth(profile).check();
  await page
    .getByRole("button", { name: "Открыть дайджест", exact: true })
    .click();
  await expect(page.getByTestId("news-card").first()).toBeVisible();
}
async function chat(page: Page) {
  await page
    .getByRole("button", { name: "Разобрать", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("textbox", { name: "Ваш вопрос по выпуску" }),
  ).toBeEnabled();
}

test("four desktop screens, public analysis and unavailable bank", async ({
  page,
}) => {
  fs.mkdirSync(artifacts, { recursive: true });
  await page.goto("/login");
  await expect(page.getByRole("radio")).toHaveCount(3);
  await page.screenshot({ path: `${artifacts}/01-login.png` });
  await page.getByRole("radio").first().check();
  await page
    .getByRole("button", { name: "Открыть дайджест", exact: true })
    .click();
  await expect(page.getByText("новостей ИИ подготовил разбор")).toBeVisible();
  await expect(page.getByTestId("news-card")).toHaveCount(4);
  await expect(
    page.getByRole("heading", { name: "Без разбора ИИ" }),
  ).toBeVisible();
  await page.screenshot({ path: `${artifacts}/02-digest.png` });
  await chat(page);
  await expect(
    page.getByRole("note", { name: "Позиция Альфа-Банка" }),
  ).toBeVisible();
  await page
    .getByRole("note", { name: "Позиция Альфа-Банка" })
    .first()
    .evaluate((element) =>
      element.scrollIntoView({ block: "center", behavior: "instant" }),
    );
  await page.screenshot({ path: `${artifacts}/03-chat.png` });
  await page
    .getByRole("button", { name: "Сводка за 3 дня", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Сводка за 3 дня", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".hcard")).not.toHaveCount(0);
  await page.screenshot({ path: `${artifacts}/04-summary.png` });
});
test("pin, feedback menu Escape, hide and undo survive reload", async ({
  page,
}) => {
  await login(page);
  const title = await page
    .getByTestId("news-card")
    .first()
    .locator("h2")
    .innerText();
  await page
    .getByRole("button", { name: "Закрепить", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("button", { name: "Открепить", exact: true }),
  ).toHaveCount(1);
  await page
    .getByRole("button", { name: "Оценить", exact: true })
    .first()
    .click();
  await expect(page.getByRole("menu")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await page
    .getByRole("button", { name: "Оценить", exact: true })
    .first()
    .click();
  await page
    .getByRole("menuitemradio", { name: "Полезно", exact: true })
    .click();
  await page
    .getByRole("button", { name: `Скрыть: ${title}`, exact: true })
    .click();
  await expect(page.getByTestId("news-card")).toHaveCount(3);
  await page.getByRole("button", { name: "Отменить", exact: true }).click();
  await expect(
    page.getByText("Новость возвращена", { exact: true }),
  ).toBeVisible();
  await expect(page.getByTestId("news-card")).toHaveCount(4);
  await page.reload();
  await expect(
    page.getByRole("button", { name: "Открепить", exact: true }),
  ).toHaveCount(1);
});
test("question, polling, reload recovery, insufficient context and no duplicate question", async ({
  page,
}) => {
  await login(page);
  await chat(page);
  const input = page.getByRole("textbox", { name: "Ваш вопрос по выпуску" });
  await input.fill("Что проверить в договоре?");
  await page.getByRole("button", { name: "Отправить вопрос" }).click();
  await expect(input).toBeDisabled();
  await expect(
    page.getByText("Что проверить в договоре?", { exact: true }),
  ).toHaveCount(1);
  await page.reload();
  await expect(
    page.getByText("Что проверить в договоре?", { exact: true }),
  ).toHaveCount(1);
  await expect(
    page.getByText("Сначала сопоставьте условия", { exact: false }),
  ).toBeVisible();
  await expect(input).toBeEnabled();
  await input.fill("Гарантирован ли рост прибыли?");
  await page.getByRole("button", { name: "Отправить вопрос" }).click();
  await expect(
    page.getByText("Недостаточно данных в выпуске", { exact: true }),
  ).toBeVisible();
});
test("archive is readable and all question controls are disabled", async ({
  page,
}) => {
  await login(page);
  await page.getByRole("button", { name: /23 октября.*Архив/ }).click();
  await expect(
    page.getByText("Архив: доступен только для чтения.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Ваш вопрос по выпуску" }),
  ).toBeDisabled();
  for (const button of await page.locator(".qchip").all())
    await expect(button).toBeDisabled();
});
test("company switch isolates role and data, logout clears previous session", async ({
  page,
}) => {
  await login(page);
  await page
    .getByRole("button", { name: /СтройМонолит.*Строительство/ })
    .click();
  await expect(page.getByTestId("news-card")).toHaveCount(2);
  await expect(page.locator(".d-co")).toContainText("финансовый директор");
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Выберите демопрофиль" }),
  ).toBeVisible();
  await page.getByRole("radio").nth(1).check();
  await page
    .getByRole("button", { name: "Открыть дайджест", exact: true })
    .click();
  await expect(page.locator(".co")).toHaveCount(1);
  await expect(page.getByTestId("news-card")).toHaveCount(2);
});
for (const [scenario, title] of [
  ["no_candidates", "Подходящих новостей пока нет"],
  ["no_supported_cards", "Нет обоснованных разборов"],
  ["retrieval_only", "Выполнен только поиск"],
  ["failed", "Выпуск не подготовлен"],
] as const) {
  test(`terminal ${scenario} does not invent analysis`, async ({ page }) => {
    await login(page);
    await page.getByLabel("Сценарий выпуска").selectOption(scenario);
    await expect(
      page.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
    await expect(page.getByTestId("news-card")).toHaveCount(0);
    if (scenario === "failed") {
      await page.getByRole("button", { name: "Повторить подготовку" }).click();
      await expect(page.getByTestId("news-card")).toHaveCount(4);
    } else
      await expect(
        page.getByText("Готовим выпуск.", { exact: false }),
      ).toHaveCount(0);
  });
}
test("queued issue completes after reload without a second issue", async ({
  page,
}) => {
  await login(page);
  await page.getByLabel("Сценарий выпуска").selectOption("queued");
  await expect(
    page.getByText(/Выпуск в очереди\.|Готовим выпуск\./),
  ).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("news-card")).toHaveCount(4);
  await page
    .getByRole("button", { name: "Сводка за 3 дня", exact: true })
    .click();
  await expect(page.locator(".ctile")).toHaveCount(2);
});
test("keyboard profile selection and desktop minimum width", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/login");
  await page.getByRole("radio").first().focus();
  await page.keyboard.press("Space");
  await page
    .getByRole("button", { name: "Открыть дайджест", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("news-card").first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    1280,
  );
});
