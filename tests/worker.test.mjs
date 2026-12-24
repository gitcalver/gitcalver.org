// Copyright © 2026 Michael Shields
// SPDX-License-Identifier: MIT

import { afterAll, test } from "bun:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { JSDOM } from "jsdom";
import { startWorker } from "./worker-server.mjs";

const worker = await startWorker();
const { response } = worker;
afterAll(worker.stop);

async function expectResponse(
  url,
  { status, location, contentType, cacheControl, bodyIncludes },
) {
  const result = await response(url);
  assert.equal(result.status, status, `${url} status`);
  if (location !== undefined) {
    assert.equal(result.headers.get("location"), location, `${url} location`);
  }
  if (contentType !== undefined) {
    assert.match(
      result.headers.get("content-type") ?? "",
      contentType,
      `${url} content-type`,
    );
  }
  if (cacheControl !== undefined) {
    assert.equal(
      result.headers.get("cache-control"),
      cacheControl,
      `${url} cache-control`,
    );
  }
  if (bodyIncludes !== undefined) {
    assert.match(await result.text(), bodyIncludes, `${url} body`);
  }
}

test("pages, redirects, content types, and caching are served as configured", async () => {
  await expectResponse("/", {
    status: 200,
    contentType: /^text\/html\b/,
    cacheControl: "public, max-age=600",
    bodyIncludes: /GitCalVer/,
  });
  await expectResponse("/getting-started", {
    status: 200,
    contentType: /^text\/html\b/,
  });
  await expectResponse("/getting-started/", {
    status: 307,
    location: "/getting-started",
  });
  await expectResponse("/getting-started.html", {
    status: 307,
    location: "/getting-started",
  });
  const currentSpec = "/spec/0.3";
  await expectResponse("/spec", {
    status: 302,
    location: currentSpec,
  });
  await expectResponse("/spec/", {
    status: 302,
    location: currentSpec,
  });
  await expectResponse("/spec/0.1", {
    status: 200,
    contentType: /^text\/html\b/,
  });
  await expectResponse("/spec/0.1/", {
    status: 307,
    location: "/spec/0.1",
  });
  await expectResponse("/spec/0.2", {
    status: 200,
    contentType: /^text\/html\b/,
  });
  await expectResponse("/spec/0.2/", {
    status: 307,
    location: "/spec/0.2",
  });
  await expectResponse("/spec/0.3", {
    status: 200,
    contentType: /^text\/html\b/,
  });
  await expectResponse("/spec/0.3/", {
    status: 307,
    location: "/spec/0.3",
  });
  await expectResponse("/sh", {
    status: 302,
    location: "/gitcalver.sh",
  });
  await expectResponse("/gitcalver.sh", {
    status: 200,
    contentType: /^text\/plain\b/,
    cacheControl: "public, max-age=600",
    bodyIncludes: /^#!\/bin\/sh/,
  });
  await expectResponse("/go", {
    status: 200,
    contentType: /^text\/html\b/,
    bodyIncludes: /name="go-import"/,
  });
  await expectResponse("/go/example", {
    status: 301,
    location: "/go",
  });
  await expectResponse("/social-card.png", {
    status: 200,
    contentType: /^image\/png\b/,
  });

  const home = await response("/");
  const fontPath = (await home.text()).match(
    /url\((\/fonts\/[^)]+\.woff2)\)/,
  )?.[1];
  assert(fontPath, "home page contains a fingerprinted WOFF2 URL");
  await expectResponse(fontPath, {
    status: 200,
    contentType: /^font\/woff2\b/,
    cacheControl: "public, max-age=31536000, immutable",
  });
});

test("each page's policy allows its inline script and style", async () => {
  for (const url of [
    "/",
    "/getting-started",
    "/compatibility",
    "/spec/0.1",
    "/spec/0.2",
    "/spec/0.3",
    "/go",
    "/not-a-real-page",
  ]) {
    const page = await response(url);
    const policy = page.headers.get("content-security-policy") ?? "";
    assert.match(policy, /^default-src 'none';/, `${url} policy`);
    const { document } = new JSDOM(await page.text()).window;
    for (const element of document.querySelectorAll("script, style")) {
      const hash = createHash("sha256")
        .update(element.textContent)
        .digest("base64");
      assert(
        policy.includes(`'sha256-${hash}'`),
        `${url} policy allows its inline ${element.localName}`,
      );
    }
    for (const element of document.querySelectorAll("*")) {
      for (const { name } of element.attributes) {
        assert(
          name !== "style" && !name.startsWith("on"),
          `${url} has no ${name} attribute, which the policy blocks`,
        );
      }
    }
  }
});

test("rule files are private and a missing page is a 404", async () => {
  await expectResponse("/_headers", { status: 404 });
  await expectResponse("/_redirects", { status: 404 });
  await expectResponse("/not-a-real-page", {
    status: 404,
    contentType: /^text\/html\b/,
    bodyIncludes: /data-page=not-found/,
  });
});

test("only workers.dev addresses are kept out of search results", async () => {
  const live = await response("/", { Host: "gitcalver.org" });
  assert.equal(live.headers.get("x-robots-tag"), null);
  const preview = await response("/", {
    Host: "0a1b2c3d-gitcalver-org-site.example.workers.dev",
  });
  assert.equal(preview.status, 200);
  assert.equal(preview.headers.get("x-robots-tag"), "noindex");
});
