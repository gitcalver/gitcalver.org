# Copyright © 2026 Michael Shields
# SPDX-License-Identifier: MIT

# Repo tasks. Hugo is pinned via the `go tool` directive in go.mod, Python and
# uv via pyproject.toml, Node tools via bun.lock, and Bun as package.json pins
# it.

.DEFAULT_GOAL := build

# package.json pins Bun as its platform builds. Recipes run this machine's as
# $(BUN) because GNU Make 3.81, which macOS ships, finds a recipe's command on
# the PATH it started with; the scripts that recipes run get the exported PATH.
BUN_BUILD := bun-$(shell uname -sm | LC_ALL=C tr 'A-Z ' 'a-z-' | sed 's/arm64/aarch64/; s/x86_64/x64/')
BUN := $(CURDIR)/node_modules/@oven/$(BUN_BUILD)/bin/bun
BUN_VERSION := $(or $(shell sed -n 's/.*"@oven\/$(BUN_BUILD)":[[:space:]]*"\([^"]*\)".*/\1/p' package.json),none)
export PATH := $(dir $(BUN)):$(PATH)

# Every target that runs Bun depends on bun-install, which runs on every make:
# bun install finds what is out of date and changes nothing otherwise. bun.lock
# is a prerequisite because, with no lockfile, bun install --frozen-lockfile
# installs whatever it resolves and succeeds. CI bootstraps from packageManager,
# so it must equal the pinned version. The install runs the pinned build when it
# is current and otherwise a Bun from outside node_modules, since the build it
# replaces may be broken or too old to read bun.lock. Its report goes to stderr
# so that stdout carries only the output of the targets that depend on it. bun
# install only warns when a download fails and keeps an older build, so the
# version is checked afterwards. The recipe deletes nothing in node_modules,
# since another make's install may be writing the build.
.PHONY: bun-install
bun-install: bun.lock
	@grep -q '"packageManager":[[:space:]]*"bun@$(BUN_VERSION)"' package.json || { echo "package.json must pin @oven/$(BUN_BUILD) and set packageManager to bun@ that version." >&2; exit 1; }
	@if test "$$($(BUN) --version 2>/dev/null)" = "$(BUN_VERSION)"; then $(BUN) install --frozen-lockfile >&2; else PATH='$(subst ','\'',$(subst $(dir $(BUN)):,,$(PATH)))' bun install --frozen-lockfile >&2; fi
	@test "$$($(BUN) --version 2>/dev/null)" = "$(BUN_VERSION)" || { echo "bun install did not install Bun $(BUN_VERSION) at $(BUN). Remove node_modules/@oven/$(BUN_BUILD)/package.json and run make again; if that fails, run bun pm cache rm first." >&2; exit 1; }

HUGO   := go tool hugo
SITE   := site
PUBLIC := $(SITE)/public
CACHE  := $(or $(TMPDIR),/tmp)/gcv-hugo-cache
SHELL_RELEASE := v20261004.2
SHELL_SHA256 := 1a9505326650bf69cb5b5ff98abf856e9b18d6529c3e7cebc9e0ba07ca735601
SHELL_PIN_FILES := ROADMAP.md $(SITE)/content/getting-started.md $(SITE)/layouts/home.html
SHELL_URL := https://github.com/gitcalver/sh/releases/download/$(SHELL_RELEASE)/gitcalver.sh
SHELL_API := https://api.github.com/repos/gitcalver/sh/releases/tags/$(SHELL_RELEASE)
# The full site render every build-dependent target starts from.
RENDER := $(HUGO) -s $(SITE) --cacheDir "$(CACHE)" --cleanDestinationDir
# Font deps (incl. the version-pinned woff2 toolchain) come from pyproject.toml;
# --no-dev skips the lint tools the build itself doesn't need.
PY       := uv run --frozen --quiet --no-dev python fonts/build.py
FONT_TEST := uv run --frozen --quiet --no-dev python -m fonts.test_build
CF       := ./node_modules/.bin/cf
RUN      := $(BUN) run --bun --no-install
FMT       := $(BUN) fmt --no-config
FMT_FILES := '**/*.{md,json,json5,yaml,yml,toml,ts,js,mjs,cjs}'
RUFF     := uv run --frozen ruff
TY       := uv run --frozen ty
LINKS    := uv run --frozen --quiet --no-dev python check_links.py
LHCI     := $(RUN) lhci

.PHONY: build serve fonts diagrams social-card vendor-sh check-toolchain check-diagrams check-fonts check-html check-links check-pins check-css check-worker check-metadata check-accessibility check-interactions lighthouse lint fmt install deploy-dry-run deploy-prebuilt deploy-preview clean

## build: render the site to site/public, and fail on a _headers line that
## Cloudflare would ignore for its length.
build:
	$(RENDER)
	@awk 'length > 2000 { print "FAIL: _headers line " NR " is over 2,000 characters"; exit 1 }' $(PUBLIC)/_headers

## serve: live-reloading dev server
serve:
	$(HUGO) server -s $(SITE) --cacheDir "$(CACHE)"

## fonts: regenerate the subsetted Inter woff2 + outlined favicon from the
## vendored TTFs, with the glyph set derived from the rendered HTML.
## A face new to the checkout gets an empty placeholder first, so the render
## that derives the glyph set can fingerprint it before the build replaces it.
## Only this target seeds: a placeholder in a deploy build or a check would be a
## silently empty font, where the render's hard failure is the right outcome.
fonts:
	$(PY) seed
	$(RENDER)
	$(PY) build $(PUBLIC)

## social-card: render the 1200×630 PNG from its editable SVG source with the
## locked Playwright browser.
social-card: bun-install
	$(BUN) scripts/build-social-card.mjs

## diagrams: regenerate the spec's commit-graph figure SVGs from their
## gitgraph.js scene definitions (offline, deterministic; no browser).
diagrams: bun-install
	$(BUN) scripts/diagrams/render.mjs

# GitHub's release API reports each asset's SHA-256 as assets[].digest (for
# example "digest": "sha256:1a95..."); the download is checked against it.
## vendor-sh: after changing SHELL_RELEASE (Renovate does), vendor that release's
## install script, set SHELL_SHA256 to its digest, point every pin at it, and
## re-pad the Markdown tables they sit in. Fails unless the download matches the
## digest GitHub reports for the release. Verify with check-html in a separate
## make invocation: this one has already read the old SHELL_SHA256.
vendor-sh: bun-install
	@set -e; \
	script=$$(mktemp); trap 'rm -f "$$script"' EXIT; trap 'exit 1' HUP INT TERM; \
	curl -fsSL -o "$$script" '$(SHELL_URL)'; \
	sha=$$(shasum -a 256 "$$script"); sha=$${sha%% *}; \
	api=$$(curl -fsSL '$(SHELL_API)' | grep -oE '"digest": *"sha256:[0-9a-f]{64}"' | head -n 1 | grep -oE '[0-9a-f]{64}' || true); \
	test -n "$$sha" && test "$$sha" = "$$api" || { echo "FAIL: downloaded sha256 $$sha != GitHub's digest for $(SHELL_RELEASE): $${api:-none}"; exit 1; }; \
	perl -pi -e 's/^SHELL_RELEASE := .*/SHELL_RELEASE := $(SHELL_RELEASE)/; s/^SHELL_SHA256 := .*/SHELL_SHA256 := '"$$sha"'/' Makefile; \
	grep -qxF 'SHELL_RELEASE := $(SHELL_RELEASE)' Makefile && grep -qxF "SHELL_SHA256 := $$sha" Makefile || { echo "FAIL: cannot set SHELL_RELEASE and SHELL_SHA256 in Makefile"; exit 1; }; \
	cp "$$script" $(SITE)/static/gitcalver.sh; \
	perl -pi -e 's/v[0-9]{8}\.[0-9]+/$(SHELL_RELEASE)/g' $(SHELL_PIN_FILES); \
	$(FMT) $(filter %.md,$(SHELL_PIN_FILES)); \
	echo "vendored $(SHELL_RELEASE) ($$sha)"
	@$(MAKE) --no-print-directory check-pins

## check-toolchain: fail unless the exact Node and Python versions pinned for
## reproducible site work are active and uv meets the floor in pyproject.toml
## (uv can't be pinned exactly: Homebrew supplies whatever is current).
check-toolchain:
	@expected=$$(cat .node-version); test "$$(node --version)" = "v$$expected" || { echo "FAIL: Node $$expected required"; exit 1; }
	@expected=$$(sed -n 's/^required-version = ">=\(.*\)"$$/\1/p' pyproject.toml); test -n "$$expected" || { echo "FAIL: cannot parse required-version in pyproject.toml"; exit 1; }; test "$$(printf '%s\n%s\n' "$$expected" "$$(uv --version | awk '{print $$2}')" | sort -V | head -n1)" = "$$expected" || { echo "FAIL: uv >=$$expected required"; exit 1; }
	@expected=$$(sed -n 's/^requires-python = "==\(.*\)"$$/\1/p' pyproject.toml); test -n "$$expected" || { echo "FAIL: cannot parse requires-python in pyproject.toml"; exit 1; }; test "$$(uv run --frozen --quiet python --version)" = "Python $$expected" || { echo "FAIL: Python $$expected required"; exit 1; }
	@echo "toolchain check OK"

## check-diagrams: byte-compare the committed figure SVGs with a clean
## regeneration from their scene definitions.
check-diagrams: bun-install
	$(BUN) scripts/diagrams/render.mjs --check

## check-fonts: byte-compare the committed Inter fonts and favicon with a clean,
## pinned regeneration, and require the IBM Plex Mono files to be as IBM
## released them and to cover every character that build.py does not leave to
## Inter; then prove that these checks and the build's guards (uncovered glyphs,
## unkept OpenType features, placeholder seeding) hold.
check-fonts: build
	$(PY) check $(PUBLIC)
	$(FONT_TEST)

## check-html: build and assert the documentation routes, versioned
## specification, redirects, go-import vanity tags, robots.txt, and hosted
## install script survive in the output.
check-html: build
	@test -f $(PUBLIC)/compatibility/index.html || { echo "FAIL: /compatibility page missing"; exit 1; }
	@test -f $(PUBLIC)/spec/0.1/index.html || { echo "FAIL: immutable /spec/0.1 page missing"; exit 1; }
	@test -f $(PUBLIC)/spec/0.2/index.html || { echo "FAIL: immutable /spec/0.2 page missing"; exit 1; }
	@test -f $(PUBLIC)/spec/0.3/index.html || { echo "FAIL: immutable /spec/0.3 page missing"; exit 1; }
	@test ! -f $(PUBLIC)/spec/index.html || { echo "FAIL: /spec must not render a page (would shadow the /spec -> /spec/0.3 redirect)"; exit 1; }
	@grep -qF 'Erratum (nonnormative).' $(PUBLIC)/spec/0.1/index.html || { echo "FAIL: /spec/0.1 erratum missing"; exit 1; }
	@grep -qF 'Erratum (nonnormative).' $(PUBLIC)/spec/0.2/index.html || { echo "FAIL: /spec/0.2 erratum missing"; exit 1; }
	@grep -qF '<strong>Version</strong>: 0.3' $(PUBLIC)/spec/0.3/index.html || { echo "FAIL: /spec/0.3 version marker missing"; exit 1; }
	@test "$$(grep -oF 'role="img"' $(PUBLIC)/spec/0.3/index.html | wc -l | tr -d ' ')" = 5 || { echo "FAIL: /spec/0.3 must render exactly 5 figures"; exit 1; }
	@grep -qF '/spec /spec/0.3 302' $(PUBLIC)/_redirects || { echo "FAIL: /spec -> /spec/0.3 redirect missing from _redirects"; exit 1; }
	@grep -qF '/spec/ /spec/0.3 302' $(PUBLIC)/_redirects || { echo "FAIL: /spec/ -> /spec/0.3 redirect missing from _redirects"; exit 1; }
	@grep -qF '<loc>https://gitcalver.org/spec/0.1</loc>' $(PUBLIC)/sitemap.xml || { echo "FAIL: /spec/0.1 missing from sitemap"; exit 1; }
	@grep -qF '<loc>https://gitcalver.org/spec/0.2</loc>' $(PUBLIC)/sitemap.xml || { echo "FAIL: /spec/0.2 missing from sitemap"; exit 1; }
	@grep -qF '<loc>https://gitcalver.org/spec/0.3</loc>' $(PUBLIC)/sitemap.xml || { echo "FAIL: /spec/0.3 missing from sitemap"; exit 1; }
	@grep -qF '<loc>https://gitcalver.org/compatibility</loc>' $(PUBLIC)/sitemap.xml || { echo "FAIL: /compatibility missing from sitemap"; exit 1; }
	@! grep -qF '<loc>https://gitcalver.org/spec</loc>' $(PUBLIC)/sitemap.xml || { echo "FAIL: redirecting /spec must not appear in sitemap"; exit 1; }
	@grep -qF 'name="go-import" content="gitcalver.org/go git https://github.com/gitcalver/go"' $(PUBLIC)/go.html || { echo "FAIL: go-import meta missing from /go.html"; exit 1; }
	@grep -qF 'name="go-source"' $(PUBLIC)/go.html || { echo "FAIL: go-source meta missing from /go.html"; exit 1; }
	@grep -qF 'http-equiv="refresh" content="0; url=https://pkg.go.dev/gitcalver.org/go"' $(PUBLIC)/go.html || { echo "FAIL: /go meta-refresh missing"; exit 1; }
	@grep -qF '/go/* /go' $(PUBLIC)/_redirects || { echo "FAIL: /go/* -> /go subpackage redirect missing from _redirects"; exit 1; }
	@! grep -qE 'name="?go-import' $(PUBLIC)/index.html || { echo "FAIL: go-import should be /go-only but appears on the home page"; exit 1; }
	@grep -qF 'Content-Signal:' $(PUBLIC)/robots.txt || { echo "FAIL: Content-Signal missing from robots.txt"; exit 1; }
	@grep -q '^Allow: /' $(PUBLIC)/robots.txt || { echo "FAIL: Allow missing from robots.txt"; exit 1; }
	@grep -qF 'Sitemap: https://gitcalver.org/sitemap.xml' $(PUBLIC)/robots.txt || { echo "FAIL: Sitemap missing from robots.txt"; exit 1; }
	@grep -q '^#!/bin/sh' $(PUBLIC)/gitcalver.sh || { echo "FAIL: /gitcalver.sh install script missing"; exit 1; }
	@grep -qF 'VERSION="$(patsubst v%,%,$(SHELL_RELEASE))"' $(PUBLIC)/gitcalver.sh || { echo "FAIL: /gitcalver.sh is not $(SHELL_RELEASE); run make vendor-sh"; exit 1; }
	@actual=$$(shasum -a 256 $(PUBLIC)/gitcalver.sh | awk '{print $$1}'); test "$$actual" = "$(SHELL_SHA256)" || { echo "FAIL: /gitcalver.sh sha256 $$actual != $(SHELL_SHA256); run make vendor-sh"; exit 1; }
	@test -f $(PUBLIC)/404.html || { echo "FAIL: custom 404 page missing"; exit 1; }
	@test -f $(PUBLIC)/social-card.png || { echo "FAIL: social card missing"; exit 1; }
	@test ! -f $(PUBLIC)/index.xml || { echo "FAIL: RSS output must remain disabled"; exit 1; }
	$(LINKS) $(PUBLIC)
	@echo "html check OK"

## check-links: build and verify every rendered internal page and fragment link.
check-links: build
	$(LINKS) $(PUBLIC)

## check-pins: fail unless every gitcalver/sh release named in the files of
## $(SHELL_PIN_FILES) is $(SHELL_RELEASE) and each of them still names it. Any
## other vYYYYMMDD.N in those files counts as a pin (vendor-sh rewrites it and
## Renovate bumps it), so write other versions without the leading v.
check-pins:
	@stale=$$(LC_ALL=C grep -HanoE 'v[0-9]{8}\.[0-9]+' $(SHELL_PIN_FILES) | awk -F: -v rel='$(SHELL_RELEASE)' '$$3 != rel'); test -z "$$stale" || { echo "FAIL: gitcalver/sh pins other than $(SHELL_RELEASE):"; echo "$$stale"; exit 1; }
	@for f in $(SHELL_PIN_FILES); do grep -qF '$(SHELL_RELEASE)' $$f || { echo "FAIL: $$f does not name $(SHELL_RELEASE)"; exit 1; }; done
	@echo "pin check OK"

## check-css: fail if the rendered code samples emit a Modus-colored Chroma
## token the trimmed syntax theme in main.css doesn't style (see check_css.py).
check-css: build
	uv run --frozen --quiet --no-dev python check_css.py $(PUBLIC)

## check-worker: serve the built site in the local Workers runtime and assert
## canonical routes, redirects, headers, content types, and private rule files.
check-worker: build bun-install
	$(BUN) test --isolate ./tests/worker.test.mjs

## check-metadata: assert canonical and social metadata, social-card dimensions,
## the noindex 404 response, and the absence of RSS in the local Workers runtime.
check-metadata: build bun-install
	$(BUN) test --isolate ./tests/metadata.test.mjs

## check-accessibility: run Axe and responsive browser assertions at 320px and
## desktop widths in both light and dark modes. Install the pinned browser with
## `node_modules/.bin/playwright install chromium` before running locally, and
## again after any Playwright version change.
check-accessibility: build bun-install
	$(BUN) tests/accessibility.mjs

## check-interactions: exercise keyboard TOCs and scrollspy, Clipboard API and
## fallback outcomes, and keyboard-accessible horizontal overflow.
check-interactions: build bun-install
	$(BUN) tests/interactions.mjs

## lighthouse: build the site and audit it with Lighthouse
## (lighthouse:recommended) via lhci's static server; see lighthouserc.cjs.
lighthouse: build bun-install
	$(LHCI) collect --config=lighthouserc.cjs
	$(LHCI) assert --config=lighthouserc.cjs

## lint: check the formatting of Markdown, JSON, TOML, YAML, JavaScript, and
## TypeScript, type-check the Worker config, and lint/typecheck the Python
## tooling; Ruff/ty walk the repo and skip the gitignored .venv, so any new
## script is covered without listing it here.
lint: bun-install actions-lock-verify-local
	$(FMT) --check $(FMT_FILES)
	$(BUN) check
	$(RUFF) format --check .
	$(RUFF) check .
	$(TY) check .

## fmt: auto-format the files that lint checks and apply safe Python fixes
fmt: bun-install
	$(FMT) $(FMT_FILES)
	$(RUFF) check --fix .
	$(RUFF) format .

## install: install the locked JavaScript tools and the pinned gh extension.
install: bun-install actions-lock-install

## deploy-dry-run: validate the deploy and write its Build Output to
## .cloudflare/output, without uploading anything; fail unless the Build Output
## holds every built file.
# cf leaves out a path that matches its default .assetsignore rules, such as
# /functions or .env, and only reports it, so the deploy would lack files that
# the checks passed on.
deploy-dry-run: build bun-install
	$(CF) deploy $(PUBLIC) --dry-run
	diff -r -x .DS_Store $(PUBLIC) .cloudflare/output/v1/workers/default/assets

## deploy-prebuilt: upload the Build Output that deploy-dry-run wrote.
# No prerequisites: in CI, a build would replace the files that the checks ran
# on, and an install would run in the step that holds the deploy token.
deploy-prebuilt:
	$(CF) deploy --prebuilt

## deploy-preview: build and deploy a Worker Preview, which serves only at its
## workers.dev address.
deploy-preview: build bun-install
	$(CF) previews deploy $(PUBLIC)

## clean: remove build output
clean:
	rm -rf $(SITE)/public $(SITE)/resources .cloudflare

.PHONY: actions-lock-install actions-lock actions-lock-verify-local actions-lock-verify

# `gh extension install` leaves an installed extension unchanged, and `--force`
# upgrades an out-of-date one to the latest release, unpinned. Remove it first.
actions-lock-install:
	installed=$$(gh extension list) && \
		if printf '%s\n' "$$installed" | grep -q '^gh actions-lock[[:space:]]'; then gh extension remove actions-lock; fi
	gh extension install github/gh-actions-lock --pin v0.5.1

actions-lock:
	gh actions-lock --no-interactive

actions-lock-verify-local:
	gh actions-lock --verify-local

actions-lock-verify:
	gh actions-lock --verify
