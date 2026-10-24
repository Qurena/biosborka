import { test, expect } from "@playwright/test";
import meJson from "../../src/api/mock/fixtures/me.single-company.json" with { type: "json" };
import readyJson from "../../src/api/mock/fixtures/issue.ready.U_57706.4of5.json" with { type: "json" };
import multiMe from "../../src/api/mock/fixtures/me.multi-company.json" with { type: "json" };
import second from "../../src/api/mock/fixtures/issue.ready.U_8318.CFO.2of5.json" with { type: "json" };
test("HTTP uses /api/v1, shows server error and never falls back to synthetic delivery", async ({
  page,
}) => {
  let loggedIn = false;
  const paths: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    paths.push(url.pathname);
    if (url.pathname.endsWith("/demo/profiles"))
      return route.fulfill({
        json: {
          profiles: [
            {
              user_id: meJson.user.user_id,
              display_name: "HTTP-профиль",
              company_id: "U_57706",
              company_label: "Компания U_57706",
              recipient_role: "CEO",
            },
          ],
        },
      });
    if (url.pathname.endsWith("/auth/demo")) {
      loggedIn = true;
      return route.fulfill({ json: { status: "ok" } });
    }
    if (url.pathname.endsWith("/me"))
      return route.fulfill(
        loggedIn
          ? {
              json: {
                ...meJson,
                companies: [
                  {
                    ...meJson.companies[0],
                    name: "Компания U_57706",
                    short_name: "Компания U_57706",
                  },
                ],
              },
            }
          : { status: 401, json: { code: "UNAUTHENTICATED" } },
      );
    if (route.request().method() === "POST")
      return route.fulfill({
        status: 503,
        json: { code: "DATABASE_UNAVAILABLE" },
      });
    return route.fulfill({
      json: { company_id: "U_57706", window_hours: 72, issues: [] },
    });
  });
  await page.goto("/login");
  await expect(page.getByText("MOCK · синтетические данные")).toHaveCount(0);
  await page.getByRole("radio").check();
  await page
    .getByRole("button", { name: "Открыть дайджест", exact: true })
    .click();
  await expect(
    page.getByText("База данных временно недоступна.", { exact: true }),
  ).toBeVisible();
  await expect(page.getByTestId("news-card")).toHaveCount(0);
  expect(paths).toContain("/api/v1/companies/U_57706/issues");
  await expect(page.getByLabel("Сценарий выпуска")).toHaveCount(0);
});

test("optimistic news state rolls back on HTTP failure", async ({ page }) => {
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/me")) return route.fulfill({ json: meJson });
    if (path.endsWith("/state"))
      return route.fulfill({
        status: 503,
        json: { code: "DATABASE_UNAVAILABLE" },
      });
    if (path.includes("/companies/") && route.request().method() === "GET")
      return route.fulfill({
        json: {
          company_id: "U_57706",
          window_hours: 72,
          issues: [readyJson.issue],
        },
      });
    return route.fulfill({ json: readyJson });
  });
  await page.goto("/companies/U_57706/digest");
  await expect(page.getByTestId("news-card")).toHaveCount(4);
  await page
    .getByRole("button", { name: "Закрепить", exact: true })
    .first()
    .click();
  await expect(
    page.getByText("База данных временно недоступна.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Открепить", exact: true }),
  ).toHaveCount(0);
});

test("changing company aborts previous request and never publishes its late response", async ({
  page,
}) => {
  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  let oldStarted = false;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/me")) return route.fulfill({ json: multiMe });
    if (path.includes("/companies/") && route.request().method() === "GET")
      return route.fulfill({
        json: {
          company_id: path.includes("U_8318") ? "U_8318" : "U_57706",
          window_hours: 72,
          issues: [],
        },
      });
    if (path === "/api/v1/companies/U_57706/issues") {
      oldStarted = true;
      await gate;
      return route.fulfill({ json: readyJson }).catch(() => undefined);
    }
    if (path === "/api/v1/companies/U_8318/issues")
      return route.fulfill({ json: second });
    return route.fulfill({ status: 404, json: { code: "NOT_FOUND" } });
  });
  await page.goto("/companies/U_57706/digest");
  await expect.poll(() => oldStarted).toBe(true);
  await page
    .getByRole("button", { name: /СтройМонолит.*Строительство/ })
    .click();
  await expect(page.getByTestId("news-card")).toHaveCount(2);
  release();
  await expect(page.locator(".d-co")).toContainText("финансовый директор");
  await expect(
    page.getByRole("heading", {
      name: readyJson.delivery.items[0].title,
      exact: true,
    }),
  ).toHaveCount(0);
});

test("expired chat hides content and stops polling", async ({ page }) => {
  let reads = 0;
  await page.clock.install();
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/me")) return route.fulfill({ json: meJson });
    if (path.endsWith("/messages")) {
      reads++;
      return route.fulfill({ status: 410, json: { code: "CHAT_EXPIRED" } });
    }
    if (path.includes("/companies/") && route.request().method() === "GET")
      return route.fulfill({
        json: {
          company_id: "U_57706",
          window_hours: 72,
          issues: [readyJson.issue],
        },
      });
    return route.fulfill({ json: readyJson });
  });
  await page.goto(`/companies/U_57706/issues/${readyJson.issue.issue_id}/chat`);
  await expect(
    page.getByText("Срок хранения чата истёк.", { exact: true }),
  ).toBeVisible();
  const stoppedAt = reads;
  await page.clock.fastForward(31_000);
  expect(reads).toBe(stoppedAt);
  await expect(page.getByRole("log")).toHaveCount(0);
});
test("HTTP queued delivery polling and source-only first rank", async ({
  page,
}) => {
  const ready = structuredClone(readyJson);
  ready.delivery.items[0].analysis =
    null as unknown as (typeof ready.delivery.items)[0]["analysis"];
  let reads = 0;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/me")) return route.fulfill({ json: meJson });
    if (path.includes("/companies/") && route.request().method() === "GET")
      return route.fulfill({
        json: {
          company_id: "U_57706",
          window_hours: 72,
          issues: [ready.issue],
        },
      });
    if (path.endsWith("/issues") || path.includes("/issues/")) {
      reads++;
      if (reads === 1)
        return route.fulfill({
          status: 202,
          json: {
            issue: {
              ...ready.issue,
              job: { ...ready.issue.job, status: "queued" },
              chat: null,
            },
            delivery: null,
            news_meta: {},
            user_state: {},
          },
        });
      return route.fulfill({ json: ready });
    }
    return route.fulfill({ status: 404, json: { code: "NOT_FOUND" } });
  });
  await page.goto("/c/U_57706/digest");
  await expect(page.getByTestId("news-card")).toHaveCount(3);
  await expect(page.locator(".big-rank")).toHaveText("2");
  expect(reads).toBeGreaterThanOrEqual(2);
});
