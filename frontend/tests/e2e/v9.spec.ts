import { test, expect } from "@playwright/test";

async function signIn(page: import("@playwright/test").Page) {
  await page.goto("/login");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page
    .getByRole("button", { name: "Открыть бизнес-дайджест", exact: true })
    .click();
  await expect(page.getByTestId("news-card")).toHaveCount(5);
}

test("saved snapshot, server-backed feedback and local comment survive reload", async ({
  page,
}) => {
  await signIn(page);
  const first = page.getByTestId("news-card").first();
  const title = await first.getByRole("heading").innerText();
  await first
    .getByRole("button", { name: "Сохранить новость и разбор", exact: true })
    .click();
  await first.getByRole("button", { name: "Бесполезно", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("combobox")
    .selectOption({ label: "Неточный разбор" });
  await page
    .getByRole("dialog")
    .getByRole("textbox")
    .fill("Уточнить связь с закупками компании.");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Отправить оценку" })
    .click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(
    first.getByRole("button", { name: "Бесполезно", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(
    first.getByRole("button", { name: "Бесполезно", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Сохранённое", exact: true }).click();
  await expect(page.getByTestId("saved-card")).toHaveCount(1);
  await expect(
    page
      .getByTestId("saved-card")
      .getByRole("heading", { name: title, exact: true }),
  ).toBeVisible();
  await page.getByTestId("saved-card").locator("summary").click();
  await expect(
    page.getByTestId("saved-card").locator(".ai-conclusion"),
  ).toBeVisible();
  await page
    .getByTestId("saved-card")
    .getByRole("button", { name: "Бесполезно", exact: true })
    .click();
  await expect(page.getByRole("dialog").getByRole("textbox")).toHaveValue(
    "Уточнить связь с закупками компании.",
  );
  await page.keyboard.press("Escape");
  await page
    .getByRole("button", { name: /СтройМонолит.*Строительство/ })
    .click();
  await page.getByRole("button", { name: "Сохранённое", exact: true }).click();
  await expect(page.getByTestId("saved-card")).toHaveCount(0);
  await page
    .getByRole("combobox", { name: "Компания", exact: true })
    .selectOption("all");
  await expect(page.getByTestId("saved-card")).toHaveCount(1);
  await page.getByRole("searchbox").fill("нет такой новости");
  await expect(page.getByTestId("saved-card")).toHaveCount(0);
  await page.getByRole("searchbox").fill("");
  await page
    .getByTestId("saved-card")
    .getByRole("button", { name: "Удалить из сохранённого" })
    .click();
  await expect(page.getByTestId("saved-card")).toHaveCount(0);
  await page
    .locator(".toast")
    .filter({ hasText: "Удалено из сохранённого" })
    .getByRole("button", { name: "Отменить", exact: true })
    .click();
  await expect(page.getByTestId("saved-card")).toHaveCount(1);
});

test("v9 layout, red marks, centered feedback and fixed chat header", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1536, height: 900 });
  await signIn(page);
  const geometry = await page.locator(".d-col").evaluate((el) => {
    const box = el.getBoundingClientRect(),
      main = el.closest("main")!.getBoundingClientRect();
    return { left: box.left - main.left, right: main.right - box.right };
  });
  expect(geometry.left).toBe(46);
  expect(geometry.right).toBe(46);
  await expect(page.locator(".d-info")).toHaveCount(0);
  const marks = await page
    .locator(".alfa-mark")
    .evaluateAll((nodes) => nodes.map((node) => getComputedStyle(node).color));
  expect(marks.every((color) => color === "rgb(239, 49, 36)")).toBe(true);
  const offsets = await page
    .locator(".news-tools-compact .usefulness button")
    .evaluateAll((nodes) =>
      nodes.map((node) => {
        const button = node.getBoundingClientRect(),
          svg = node.querySelector("svg")!.getBoundingClientRect();
        return (
          Math.abs(button.x + button.width / 2 - svg.x - svg.width / 2) +
          Math.abs(button.y + button.height / 2 - svg.y - svg.height / 2)
        );
      }),
    );
  expect(offsets.every((offset) => offset < 1)).toBe(true);
  await page
    .getByRole("button", { name: "Разобрать", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("textbox", { name: "Ваш вопрос по выпуску" }),
  ).toBeEnabled();
  const before = await page.locator(".chat-fixed-head").boundingBox();
  await page
    .locator(".chat-scroll")
    .evaluate((el) => (el.scrollTop = el.scrollHeight));
  const after = await page.locator(".chat-fixed-head").boundingBox();
  expect(after?.y).toBe(before?.y);
  expect(
    await page
      .locator(".ai-conclusion>p")
      .first()
      .evaluate((el) => getComputedStyle(el).fontSize),
  ).toBe("14px");
  await page.setViewportSize({ width: 900, height: 900 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    900,
  );
});

test("dismissed advertising stays hidden in another company", async ({
  page,
}) => {
  await signIn(page);
  await page
    .getByRole("button", { name: "Скрыть рекламный макет left", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Скрыть рекламный макет right", exact: true })
    .click();
  await page
    .getByRole("button", { name: /СтройМонолит.*Строительство/ })
    .click();
  await expect(page.getByTestId("news-card")).toHaveCount(5);
  await expect(page.locator(".demo-promo")).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("news-card")).toHaveCount(5);
  await expect(page.locator(".demo-promo")).toHaveCount(0);
});
