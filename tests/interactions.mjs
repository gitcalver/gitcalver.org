// Copyright © 2026 Michael Shields
// SPDX-License-Identifier: MIT

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import process from "node:process";

import { chromium } from "playwright";

import { startWorker } from "./worker-server.mjs";

// Renovate ignores tests/ (:ignoreModulesAndTests), so the release is read
// from the Makefile, which it does bump.
const shellRelease = readFileSync(
  new URL("../Makefile", import.meta.url),
  "utf8",
).match(/^SHELL_RELEASE := (v\d{8}\.\d+)$/m)?.[1];
assert.ok(shellRelease, "Makefile defines SHELL_RELEASE");

const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
const worker = await startWorker();
let browser;

async function waitForCopyState(page, selector, state) {
  await page.waitForFunction(
    ({ buttonSelector, expectedState }) =>
      document.querySelector(buttonSelector)?.dataset.state === expectedState,
    { buttonSelector: selector, expectedState: state },
  );
}

try {
  browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
  });

  const successContext = await browser.newContext({
    viewport: { width: 1280, height: 900 },
  });
  await successContext.addInitScript(() => {
    window.__copiedText = null;
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: async (text) => {
          window.__copiedText = text;
        },
      },
    });
  });
  const successPage = await successContext.newPage();
  await successPage.goto(`${worker.base}/`);
  const firstCopy = successPage.locator(".copy").first();
  await firstCopy.focus();
  await successPage.keyboard.press("Enter");
  await waitForCopyState(successPage, ".copy", "success");
  assert.equal(
    await successPage.evaluate(() => window.__copiedText),
    `curl -fsSLO https://github.com/gitcalver/sh/releases/download/${shellRelease}/gitcalver.sh\nchmod +x gitcalver.sh`,
    "keyboard activation writes the exact install command",
  );
  assert.equal(
    await firstCopy.locator(".copy-label").textContent(),
    "Copied",
    "success is visible on the control",
  );
  await successPage.waitForFunction(
    () =>
      document.querySelector(".copy-status")?.textContent ===
      "Copied to clipboard.",
  );
  assert.equal(
    await firstCopy
      .locator(".copy-icon-success")
      .evaluate((element) => getComputedStyle(element).display),
    "block",
    "success uses the check icon",
  );
  assert.equal(
    await successPage.evaluate(() => document.activeElement?.className),
    "copy",
    "copy success preserves keyboard focus",
  );
  await successContext.close();

  const fallbackContext = await browser.newContext({
    viewport: { width: 1280, height: 900 },
  });
  await fallbackContext.addInitScript(() => {
    window.__fallbackCopiedText = null;
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: undefined,
    });
    document.execCommand = (command) => {
      if (command !== "copy") return false;
      window.__fallbackCopiedText = document.activeElement?.value;
      return true;
    };
  });
  const fallbackPage = await fallbackContext.newPage();
  await fallbackPage.goto(`${worker.base}/`);
  const secondCopy = fallbackPage.locator(".copy").nth(1);
  await secondCopy.click();
  await fallbackPage.waitForFunction(
    () => document.querySelectorAll(".copy")[1]?.dataset.state === "success",
  );
  assert.equal(
    await fallbackPage.evaluate(() => window.__fallbackCopiedText),
    "./gitcalver.sh",
    "the synchronous fallback copies when the Clipboard API is denied",
  );
  assert.equal(
    await fallbackPage.evaluate(() => document.activeElement?.className),
    "copy",
    "fallback copy returns focus to the control",
  );
  await fallbackContext.close();

  const failureContext = await browser.newContext({
    viewport: { width: 1280, height: 900 },
  });
  await failureContext.addInitScript(() => {
    window.__legacyFallbackAttempted = false;
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: async () => {
          throw new Error("permission denied");
        },
      },
    });
    document.execCommand = () => {
      window.__legacyFallbackAttempted = true;
      return true;
    };
  });
  const failurePage = await failureContext.newPage();
  await failurePage.goto(`${worker.base}/`);
  const thirdCopy = failurePage.locator(".copy").nth(2);
  await thirdCopy.click();
  await failurePage.waitForFunction(
    () => document.querySelectorAll(".copy")[2]?.dataset.state === "error",
  );
  assert.equal(
    await thirdCopy.locator(".copy-label").textContent(),
    "Try again",
    "copy failure is visible on the control",
  );
  await failurePage.waitForFunction(
    () =>
      document.querySelectorAll(".copy-status")[2]?.textContent ===
      "Couldn’t copy. Select the command and copy it manually.",
  );
  assert.equal(await thirdCopy.isEnabled(), true, "failed copy can be retried");
  assert.equal(
    await failurePage.evaluate(() => window.__legacyFallbackAttempted),
    false,
    "a rejected modern copy does not attempt a late synchronous fallback",
  );
  assert.equal(
    await thirdCopy
      .locator(".copy-icon-error")
      .evaluate((element) => getComputedStyle(element).display),
    "block",
    "failure uses the error icon",
  );
  await failureContext.close();

  const desktopContext = await browser.newContext({
    reducedMotion: "reduce",
    viewport: { width: 1280, height: 900 },
  });
  const desktopPage = await desktopContext.newPage();
  await desktopPage.goto(`${worker.base}/getting-started`);
  const desktopToc = desktopPage.locator(".toc-desktop");
  assert.equal(await desktopToc.isVisible(), true, "desktop TOC is visible");
  assert.equal(
    await desktopPage.locator(".toc-mobile").isVisible(),
    false,
    "mobile TOC is hidden at desktop width",
  );
  assert.equal(
    await desktopToc.getByRole("link").count(),
    8,
    "desktop TOC contains each section",
  );
  assert.equal(
    await desktopPage.evaluate(
      () =>
        CSS.supports("scroll-target-group", "auto") &&
        CSS.supports("selector(a:target-current)"),
    ),
    true,
    "the test browser supports the native scrollspy contract",
  );
  assert.equal(
    await desktopToc
      .locator("nav > ul")
      .evaluate((list) => getComputedStyle(list).scrollTargetGroup),
    "auto",
    "the TOC establishes a native scroll target group",
  );
  const goLink = desktopToc.getByRole("link", { name: "Go", exact: true });
  await goLink.focus();
  await desktopPage.keyboard.press("Enter");
  await desktopPage.waitForFunction(() => location.hash === "#go");
  assert.equal(
    await desktopPage
      .locator("#go")
      .evaluate((heading) => heading.getBoundingClientRect().top >= 62),
    true,
    "TOC navigation leaves the heading below the sticky header",
  );
  await desktopContext.close();

  const mobileContext = await browser.newContext({
    viewport: { width: 320, height: 800 },
  });
  const mobilePage = await mobileContext.newPage();
  await mobilePage.goto(`${worker.base}/getting-started`);
  assert.equal(
    await mobilePage.locator(".toc-desktop").isVisible(),
    false,
    "desktop TOC is hidden at mobile width",
  );
  const mobileToc = mobilePage.locator(".toc-mobile");
  assert.equal(await mobileToc.isVisible(), true, "mobile TOC is visible");
  assert.equal(
    await mobileToc.evaluate((details) => details.open),
    false,
    "mobile TOC starts collapsed",
  );
  const summary = mobileToc.locator("summary");
  await summary.focus();
  await mobilePage.keyboard.press("Space");
  assert.equal(
    await mobileToc.evaluate((details) => details.open),
    true,
    "Space opens the mobile TOC",
  );
  await mobilePage.keyboard.press("Tab");
  assert.equal(
    await mobilePage.evaluate(() => document.activeElement?.textContent),
    "Shell script",
    "the first mobile TOC link follows its summary in keyboard order",
  );
  await mobileContext.close();

  const overflowContext = await browser.newContext({
    javaScriptEnabled: false,
    viewport: { width: 320, height: 800 },
  });
  const overflowPage = await overflowContext.newPage();
  await overflowPage.goto(`${worker.base}/compatibility`);
  await overflowPage.evaluate(() => document.fonts.ready);
  const table = overflowPage.locator(".prose table").first();
  await table.waitFor();
  await overflowPage.waitForFunction(
    () =>
      document.querySelector(".prose table")?.dataset.horizontalScroll ===
      "true",
  );
  assert.equal(
    await table.getAttribute("tabindex"),
    "0",
    "overflowing table enters the keyboard order",
  );
  assert.match(
    await table.getAttribute("aria-describedby"),
    /horizontal-scroll-instructions/,
    "overflowing table exposes keyboard instructions",
  );
  await table.focus();
  const overflow = await table.evaluate((element) => ({
    active: document.activeElement === element,
    clientWidth: element.clientWidth,
    scrollWidth: element.scrollWidth,
  }));
  assert.equal(overflow.active, true, "overflowing table accepts focus");
  assert(
    overflow.scrollWidth > overflow.clientWidth,
    "table content overflows horizontally",
  );
  await table.evaluate((element) => {
    element.scrollLeft = element.scrollWidth;
  });
  assert(
    (await table.evaluate((element) => element.scrollLeft)) > 0,
    "table accepts horizontal scrolling",
  );
  await overflowPage.goto(`${worker.base}/getting-started`);
  const codeExample = overflowPage.locator(".prose pre").first();
  assert.equal(
    await codeExample.getAttribute("tabindex"),
    "0",
    "rendered code examples enter the keyboard order",
  );
  assert.equal(
    await codeExample.getAttribute("aria-label"),
    "Code example",
    "rendered code examples have an accessible label",
  );
  assert.match(
    await codeExample.getAttribute("aria-describedby"),
    /horizontal-scroll-instructions/,
    "rendered code examples expose keyboard instructions",
  );
  await overflowPage.goto(`${worker.base}/spec/0.3`);
  const figure = overflowPage
    .locator('.prose figure[data-horizontal-scroll="true"]')
    .first();
  await figure.waitFor();
  assert.equal(
    await figure.getAttribute("tabindex"),
    "0",
    "overflowing figure enters the keyboard order",
  );
  assert.match(
    await figure.getAttribute("aria-describedby"),
    /horizontal-scroll-instructions/,
    "overflowing figure exposes keyboard instructions",
  );
  await figure.focus();
  const figureOverflow = await figure.evaluate((element) => ({
    active: document.activeElement === element,
    clientWidth: element.clientWidth,
    scrollWidth: element.scrollWidth,
  }));
  assert.equal(figureOverflow.active, true, "overflowing figure accepts focus");
  assert(
    figureOverflow.scrollWidth > figureOverflow.clientWidth,
    "figure content overflows horizontally",
  );
  await figure.evaluate((element) => {
    element.scrollLeft = element.scrollWidth;
  });
  assert(
    (await figure.evaluate((element) => element.scrollLeft)) > 0,
    "figure accepts horizontal scrolling",
  );
  await overflowContext.close();

  const rolloverContext = await browser.newContext({
    reducedMotion: "reduce",
    viewport: { width: 1280, height: 900 },
  });
  const rolloverPage = await rolloverContext.newPage();
  // The clock runs in real time until paused; starting a minute early keeps a
  // slow page load from reaching midnight before the pause.
  await rolloverPage.clock.install({
    time: new Date("2026-12-31T23:59:00.000Z"),
  });
  await rolloverPage.goto(`${worker.base}/`);
  await rolloverPage.clock.pauseAt(new Date("2026-12-31T23:59:59.500Z"));
  assert.equal(
    await rolloverPage.locator("#gcv-date").textContent(),
    "20261231",
    "the client renders the current UTC date",
  );
  assert.equal(
    await rolloverPage.locator("#gcv-run-out").textContent(),
    "20261231.1",
    "the run-it output renders the current UTC date",
  );
  assert.equal(
    await rolloverPage.locator("#gcv-run-arg").textContent(),
    "20261231.1",
    "the run-it reverse argument renders the current UTC date",
  );
  await rolloverPage.clock.fastForward(1600);
  assert.equal(
    await rolloverPage.locator("#gcv-date").textContent(),
    "20270101",
    "the example rolls over after UTC midnight",
  );
  assert.equal(
    await rolloverPage.locator("#gcv-date-val").textContent(),
    "20270101",
    "the legend rolls over with the example",
  );
  assert.deepEqual(
    await rolloverPage
      .locator("#gcv-year, #gcv-month, #gcv-day")
      .allTextContents(),
    ["2027", "01", "01"],
    "the year, month, and day cells roll over",
  );
  assert.equal(
    await rolloverPage.locator("#gcv-version").getAttribute("aria-label"),
    "Example version 20270101.1",
    "the accessible version label rolls over",
  );
  assert.match(
    await rolloverPage.locator("#gcv-today").textContent(),
    /Today is 2027-01-01 in UTC.*20270101\.1/s,
    "the explanatory sentence rolls over",
  );
  assert.deepEqual(
    await rolloverPage.locator("#gcv-today .mono").allTextContents(),
    ["20270101.1"],
    "only the version is monospace in the explanatory sentence",
  );
  assert.deepEqual(
    await rolloverPage.locator("#gcv-today strong").allTextContents(),
    ["2027-01-01", "first"],
    "the explanatory sentence bolds the date and “first”",
  );
  assert.equal(
    await rolloverPage.locator("#gcv-run-out").textContent(),
    "20270101.1",
    "the run-it output rolls over",
  );
  assert.equal(
    await rolloverPage.locator("#gcv-run-arg").textContent(),
    "20270101.1",
    "the run-it reverse argument rolls over",
  );
  assert.equal(
    await rolloverPage.locator("#gcv-today").evaluate((paragraph) => {
      const date = paragraph.querySelector("strong");
      // The reduced-motion stylesheet gives every element a 0.01ms transition,
      // which would defer these width changes past this synchronous loop.
      paragraph.style.setProperty("transition", "none", "important");
      let splits = 0;
      for (let width = 90; width <= 330; width += 2) {
        paragraph.style.width = `${width}px`;
        if (date.getClientRects().length > 1) splits += 1;
      }
      return splits;
    }),
    0,
    "the date never breaks across lines",
  );
  await rolloverContext.close();

  const staticContext = await browser.newContext({
    javaScriptEnabled: false,
    viewport: { width: 1280, height: 900 },
  });
  const staticPage = await staticContext.newPage();
  await staticPage.goto(`${worker.base}/`);
  const buildDate = await staticPage.locator("#gcv-date").textContent();
  assert.match(buildDate, /^\d{8}$/, "the static page renders a build date");
  assert.deepEqual(
    await staticPage.locator("#gcv-today .mono").allTextContents(),
    [`${buildDate}.1`],
    "only the version is monospace in the static sentence",
  );
  assert.deepEqual(
    await staticPage.locator("#gcv-today strong").allTextContents(),
    [
      "first",
      `${buildDate.slice(0, 4)}-${buildDate.slice(4, 6)}-${buildDate.slice(6)}`,
    ],
    "the static sentence bolds “first” and the date",
  );
  assert.deepEqual(
    await staticPage.locator("#gcv-run-out, #gcv-run-arg").allTextContents(),
    [`${buildDate}.1`, `${buildDate}.1`],
    "the static run-it sample shows the build date",
  );
  await staticContext.close();

  console.log(
    "interaction tests OK (copy success/fallback/failure, TOCs, CSS scrollspy contract, rendered overflow, UTC rollover, static date fallback)",
  );
} finally {
  if (browser) await browser.close();
  await worker.stop();
}
