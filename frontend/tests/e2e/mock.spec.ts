import { test, expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import fs from "node:fs";
const artifacts = "../docs/frontend/screenshots";
async function login(page: Page, profile = 0) {
  await page.goto("/login");
  if (profile) {
    await page.locator(".demo-profile-switcher summary").click();
    await page
      .getByRole("combobox", { name: "???????????", exact: true })
      .selectOption({ index: profile });
  }
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page.locator(".digest-entry .btn-primary").click();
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
  await expect(page.locator(".demo-profile-switcher option")).toHaveCount(3);
  await page.screenshot({ path: `${artifacts}/01-login.png` });

  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page.locator(".digest-entry .btn-primary").click();
  await expect(page.getByTestId("news-card")).toHaveCount(5);
  await expect(
    page.getByTestId("news-card").last().locator(".read-analysis"),
  ).toHaveAttribute("href");
  await page.screenshot({ path: `${artifacts}/02-digest.png` });
  await chat(page);
  await expect(
    page.getByRole("region", { name: "Аналитика Альфа-Банка" }),
  ).toBeVisible();
  await page
    .getByRole("region", { name: "Аналитика Альфа-Банка" })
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
  await page
    .getByTestId("news-card")
    .first()
    .locator(".card-more summary")
    .click();
  await page
    .getByRole("button", { name: "Закрепить в выпуске", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("button", { name: "Открепить", exact: true }),
  ).toHaveCount(1);
  await page
    .getByTestId("news-card")
    .first()
    .locator(".card-more summary")
    .click();
  await page
    .getByRole("button", { name: "Полезно", exact: true })
    .first()
    .click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page
    .getByRole("button", { name: "Полезно", exact: true })
    .first()
    .click();
  await page
    .getByRole("button", { name: "Отправить оценку", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page
    .getByTestId("news-card")
    .first()
    .locator(".card-more summary")
    .click();
  await page
    .getByRole("button", { name: "Скрыть новость", exact: true })
    .click();
  await expect(page.getByTestId("news-card")).toHaveCount(4);
  await page.getByRole("button", { name: "Отменить", exact: true }).click();
  await expect(
    page.getByText("Новость возвращена", { exact: true }),
  ).toBeVisible();
  await expect(page.getByTestId("news-card")).toHaveCount(5);
  await page.reload();
  await page
    .getByTestId("news-card")
    .first()
    .locator(".card-more summary")
    .click();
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
test("previous-day issue accepts questions and preserves answers after reload", async ({
  page,
}) => {
  await login(page);
  await page.getByRole("button", { name: /23 октября.*Доступен/ }).click();
  await expect(
    page.getByText(
      "Обсуждайте новости этого выпуска. Ответы опираются на сохранённый контекст.",
      { exact: true },
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Ваш вопрос по выпуску" }),
  ).toBeEnabled();
  for (const button of await page.locator(".qchip").all())
    await expect(button).toBeEnabled();
  await page
    .getByRole("textbox", { name: "Ваш вопрос по выпуску" })
    .fill("Что проверить по вчерашнему выпуску?");
  await page.getByRole("button", { name: "Отправить вопрос" }).click();
  await expect(page.locator(".ai-followup-answer")).toHaveCount(1);
  await page.reload();
  await expect(page.locator(".ai-followup-answer")).toHaveCount(1);
});
test("company switch isolates role and data, logout clears previous session", async ({
  page,
}) => {
  await login(page);
  await page
    .getByRole("button", { name: /СтройМонолит.*Строительство/ })
    .click();
  await expect(page.getByTestId("news-card")).toHaveCount(5);
  await expect(page.locator(".d-co")).toContainText("финансовый директор");
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Вход в Альфа-Бизнес" }),
  ).toBeVisible();
  await page.locator(".demo-profile-switcher summary").click();
  await page
    .getByRole("combobox", { name: "Демопрофиль", exact: true })
    .selectOption({ index: 1 });
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page.locator(".digest-entry .btn-primary").click();
  await expect(page.locator(".co")).toHaveCount(1);
  await expect(page.getByTestId("news-card")).toHaveCount(5);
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
    await expect(
      page.getByRole("button", { name: "Разобрать", exact: true }),
    ).toHaveCount(0);
    if (scenario === "failed") {
      await page.getByRole("button", { name: "Повторить подготовку" }).click();
      await expect(page.getByTestId("news-card")).toHaveCount(5);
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
  await expect(page.getByTestId("news-card")).toHaveCount(5);
  await page
    .getByRole("button", { name: "Сводка за 3 дня", exact: true })
    .click();
  await expect(page.locator(".ctile")).toHaveCount(2);
});
test("keyboard sign-in and desktop minimum width", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/login");
  await expect(page.locator("button[type=submit]")).toBeEnabled();
  await page.locator("button[type=submit]").focus();
  await page.keyboard.press("Enter");
  await page.locator(".digest-entry .btn-primary").click();
  await expect(page.getByTestId("news-card")).toHaveCount(5);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    1280,
  );
});
