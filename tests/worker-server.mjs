// Copyright © 2026 Michael Shields
// SPDX-License-Identifier: MIT

import path from "node:path";

import { Miniflare } from "miniflare";

import config from "../cloudflare.config.ts";

const directory = path.join(import.meta.dirname, "..", "site", "public");
const { name, compatibilityDate, assets } = config.worker;

export async function startWorker() {
  const miniflare = new Miniflare({
    enableDevRegistry: false,
    workers: [
      {
        config: {
          name,
          compatibilityDate,
          assets: { ...assets, directory, hasUserWorker: false },
          // Miniflare requires a script even when every request goes to the
          // assets.
          manifest: {
            mainModule: "index.js",
            modulesRoot: "/",
            modules: {
              "index.js": { type: "esm", contents: "export default {}" },
            },
          },
        },
      },
    ],
  });
  const base = (await miniflare.ready).origin;
  return {
    base,
    // Not Miniflare's dispatchFetch: Bun ignores the undici option it relies
    // on, and the request would go to the live site.
    response: (url, headers) =>
      fetch(`${base}${url}`, { headers, redirect: "manual" }),
    stop: () => miniflare.dispose(),
  };
}
