// Optional local visual comparison. Requires the original user-supplied package.
import { chromium } from "@playwright/test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { mkdirSync } from "node:fs";
const browser = await chromium.launch();
try {
  const page = await browser.newPage({
    viewport: { width: 1720, height: 1200 },
  });
  await page.route(/^https?:/, (route) => route.abort());
  await page.goto(
    pathToFileURL(
      resolve(
        "../data/frontend-reference/codex-frontend-package/reference/alfa-digest-prototype.html",
      ),
    ).href,
  );
  await page.locator('[data-p="step"][data-v="feed"]').click();
  await page.locator(".card-top").waitFor();
  mkdirSync("../docs/frontend/screenshots", { recursive: true });
  await page
    .locator("#frame")
    .screenshot({ path: "../docs/frontend/screenshots/00-reference.png" });
} finally {
  await browser.close();
}
