<!-- Copyright © 2026 Michael Shields. SPDX-License-Identifier: CC-BY-4.0 -->

# gitcalver.org

The specification and documentation site for [GitCalVer](https://gitcalver.org),
a versioning scheme that derives unique, increasing `YYYYMMDD.N` versions from a
default branch’s git history.

The implementations live in separate repositories:

- [`gitcalver/sh`](https://github.com/gitcalver/sh)—POSIX shell reference
  implementation, conformance suite, and GitHub Action
- [`gitcalver/python`](https://github.com/gitcalver/python)—Python API, CLI, and
  Hatch plugin
- [`gitcalver/go`](https://github.com/gitcalver/go)—standalone Go CLI
- [`gitcalver/rust`](https://github.com/gitcalver/rust)—experimental Rust port

## Work on the site

The site is built with Hugo. Node is pinned in `.node-version` and Bun in
`package.json`; `pyproject.toml` pins Python exactly and sets a uv version
floor, and JavaScript and Python dependencies are locked in `bun.lock` and
`uv.lock`. The `make` targets that need a JavaScript tool install it first; the
first install needs a Bun on `PATH`.

```sh
make build   # render to site/public
make serve   # run the local development server
make lint    # check formatting, the Worker config, and the Python tooling
```

Each `Makefile` target has a `##` description, and CI runs the `check-*` guards.
`make check-accessibility`, `make check-interactions`, and `make social-card`
need the locked browser, installed with
`node_modules/.bin/playwright install chromium` and reinstalled after any
Playwright version change. On a fresh checkout, run `make bun-install` before
installing it.

Run `make fonts` and commit the regenerated font files whenever rendered text
introduces a codepoint that the Inter subsets lack. IBM Plex Mono is served as
IBM's own files; see [fonts/README.md](fonts/README.md).

GitHub Actions deploys the Cloudflare Static Assets Worker from `main` after the
Check workflow’s tests pass. `cf` deploys the Build Output written from the
`site/public` files that the checks ran on. Canonical pages omit trailing
slashes. Keep internal links in that form.

See [ROADMAP.md](ROADMAP.md) for release status and planned work.
