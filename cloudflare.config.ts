// Copyright © 2026 Michael Shields
// SPDX-License-Identifier: MIT

import { defineConfig } from "cf/config";

export default defineConfig({
  worker: {
    name: "gitcalver-org-site",
    compatibilityDate: "2026-06-08",
    // With no route here, workersDev defaults to true and would serve a second
    // public copy of the site; previewUrls follows it unless set.
    workersDev: false,
    previewUrls: true,
    assets: {
      // Canonical page URLs carry no trailing slash.
      htmlHandling: "drop-trailing-slash",
      notFoundHandling: "404-page",
    },
  },
});
