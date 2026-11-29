# arch-doc

Builds and checks a formal, visual architecture spec: D2 sketch diagrams rendered to static,
sanitised SVG; facts checked against their sources; one Markdown article out. Generic framework
(AGENTS.base.md, "Framework first, data on the side"): every specific value (title, author,
denylist of private names, repo locations) comes from the data file `config/arch-doc.data.json`.
The data file's `denylist` must be a non-empty list of strings: a missing, empty or malformed one is
an error in every tool, so the privacy lint never runs empty. Python standard library only, plus the pinned D2 (WASM build, run by Node) for rendering.

## Files

| File | Does | Needs |
|---|---|---|
| `render.py`, `render_d2.mjs` | `.d2` to sanitised `.svg` with a `source-sha256` and `body-sha256` header; every diagram in D2's sketch mode; `--check-stale` | Node, Liberation Sans (`--check-stale`: neither) |
| `svg_sanitize.py` | cleans SVGs; `--check` validates | Python |
| `drift.py` | checks the facts in `facts.toml`; `--local`; `--rehash ID` | Python 3.11+ (`tomllib`) |
| `build.py` | one Notes-ready folder; `internal`: `body.md`, `meta.toml`, the SVGs; `public`: `report.html` and `meta.toml` | Python, git |
| `report.py` | the public page: Markdown subset to HTML, sketch SVGs inlined (no `style=`, colours as tokens), the host's report rules, the text the lints read | Python |
| `audit.py` | cross-repo audit (run on demand; a weekly schedule is planned): fresh sparse clones, drift over every fact, a short report | Python, git, network |
| `privacy.py` | shared lint: e-mails, session ids, 9+ digit runs, long hex runs, denylist; also on the text with invisible (Cf) characters dropped and NFKC applied. `public_lint`: the stricter checks of the public profile | Python |
| `package.json`, `package-lock.json` | pin `@terrastruct/d2` (D2's WASM build and JS API) to an exact version | npm |
| `tests/` | unit tests on synthetic fixtures | Python |
| `phone_tables_check.cjs` | phone layout check of the public report: at 390px, in light and dark, no table is wider than its box (run by hand and in the Notes dry run; not in CI) | Node, Playwright, Chromium |

## Commands

```sh
cd tools/arch-doc && npm ci --ignore-scripts && cd ../..        # once; no browser needed
python3 tools/arch-doc/render.py                                # all diagrams (or --only NAME)
python3 tools/arch-doc/render.py --check-stale                  # CI
python3 tools/arch-doc/svg_sanitize.py --check docs/architecture/diagrams/out/*.svg
python3 tools/arch-doc/drift.py --local                         # CI: this repo's facts; SKIP the rest
python3 tools/arch-doc/drift.py                                 # every repo (needs the other checkouts)
python3 tools/arch-doc/drift.py --rehash ID                     # after updating the chapter
python3 tools/arch-doc/build.py --profile internal --out /tmp/spec   # the full spec (default profile)
python3 tools/arch-doc/build.py --profile public --out /tmp/post      # the article Notes publishes
python3 -m unittest discover -s tools/arch-doc/tests -v
```

Fonts for measuring labels: `ARCH_DOC_FONT_DIR` (default `/usr/share/fonts/truetype/liberation`).
Other repositories: the data file's `repos` map (relative to this checkout), or
`ARCH_DOC_REPO_<NAME>`. There is no git fallback: a file missing from the working tree (a sparse
checkout included) is DRIFT.

## Using it from another repository

The tool is generic: every specific value comes from the consuming repository's
`config/arch-doc.data.json`, and the spec lives in that repository's `docs/architecture/`. Consume the
tool by pinned reference (for example the agent-harness submodule at `.kit/harness`) and run it from the
consuming repository's root (this matters: run from inside the tool checkout, the git top level
is the tool's own repo; outside any git checkout, set `ARCH_DOC_ROOT`), e.g. `python3 .kit/harness/tools/arch-doc/drift.py --local`. The root is
`$ARCH_DOC_ROOT`, else the git top level of the current directory, else two folders above the tool
(`_root.py`). `schedules.py` names the local repository from the data file's `verified_repo`.
Rendering needs `npm ci --ignore-scripts` inside the tool folder once.

## Rendering rules

- **The standard (design decision 2026-11-16): D2 in sketch mode.** It replaces the hand-drawn
  Mermaid standard. Every diagram, internal and public, is a D2 text file rendered with
  `sketch: true` and the ELK layout (`RENDER_OPTIONS` in `render.py`), by the pinned
  `@terrastruct/d2` (WASM, run by `render_d2.mjs` in Node; no browser, no network). D2 sketches
  every diagram type, so there are no exceptions: sequence diagrams are `shape: sequence_diagram`
  and the radar is a 2 x 2 grid of containers. A picture drawn by hand or in another tool is never
  committed as a diagram: the D2 source is the diagram.
- **One look:** `diagrams/_theme.d2` holds the theme overrides, one class per zone or role
  (owner, hub, agent, vendor, infra, edge, secret, public, plus zone, title, note, actor, group,
  start, stop and the dashed edge classes `maybe` and `reply`), the type sizes (node labels 20px,
  edge labels 18px, titles 24px) and the edge style. `render.py` puts it in front of every
  diagram before compiling (D2 applies an imported file's globs only inside that file). Every
  colour in it is in `report.PALETTE` (a test checks), so public figures recolour with the page.
  Files named `_*.d2` are shared files, never diagrams.
- **Fonts (decided 2026-11-16): none embedded.** D2 embeds its font as `@font-face` with a
  `data:` URL. The sanitiser keeps refusing `@font-face` and every `data:` URL, and the Notes
  report CSP is `font-src 'self'` (a `data:` font there is a CSP violation), so `postprocess()`
  removes the embedded fonts and every label uses `Helvetica, Arial, sans-serif`. Labels are
  measured with Liberation Sans (Arial's metrics), so measured and drawn widths match.
- **Post-processing** (`render.postprocess`, before the sanitiser; deterministic): D2's hashed id
  becomes `d-<name>` (the outer `<svg>` gets it as its id) and marker ids are numbered, so renders
  repeat; `data-d2-version` and D2's background rect go; at-rules (`@font-face`, `@media`) go;
  the sketch overlay's `fill: url(#streaks-...)` moves from CSS onto the overlay elements as a
  local `fill` attribute; CSS rules no element uses and class names no rule uses (D2's base64
  ids) go; hex colours are lower-cased.
- The first line records the sha256 of the source and of the sanitised body; the source hash
  covers the `.d2` file, every shared `_*.d2` file and the render settings, so `--check-stale`
  catches an old render and a hand edit of a committed SVG.
- Path and polygon data keep one decimal (the cleaner rounds them; idempotent). Colours in
  `rgb()`/`rgba()` become hex; long decimals are rounded to 2 places.
- Diagram style: short labels (two short lines at most); one class per zone or role; link to
  nodes, not to whole containers, where the layout allows; keep the natural width near or under
  950 px so 20px labels stay at least about 15px in a 720 px column; hexagons for decisions.
  Public diagrams are `pub-*.d2`. Internal diagrams carry a title (`title: "..." {class: title;
  near: top-center}`).

## The sanitiser

Fail closed, by allowlist (`ALLOWED_ELEMENTS`, `ALLOWED_ATTRS` in `svg_sanitize.py`):

| Rule | Clean | `--check` |
|---|---|---|
| Elements: SVG namespace and on the list only (no `script`, `a`, `image`, `foreignObject`, other namespaces, `set`, `animate*`, `discard`); D2's `pattern` and `mask` are on it (they only paint; their children are checked like any other) | removes them (unwraps `<a>`; fails on `foreignObject`) | rejects |
| Attributes: on the global list only (D2 added `patternUnits`, `patternContentUnits`, `maskUnits`, `maskContentUnits`, `mask`); `href` / `xlink:href` only as `#fragment`; any value with `(`, `mask` and `fill` included, only `url(#id)`; no `on*` | removes them | rejects |
| CSS (`<style>` and attribute values): `url(#id)` only; no `@import`, `@font-face`, `image-set(`, `image(`, `cross-fade(`, `element(`; no quoted URL scheme; balanced parentheses | drops comments, decodes escapes, removes external `url()` and `@import`, then fails on anything left | rejects, including any backslash or CSS comment |
| Raw markup: XML comments, processing instructions, `<!` declarations | refuses DOCTYPE/ENTITY | rejects all but the exact first-line header |
| Privacy: 9+ digit runs (outside geometry), e-mails, session ids, long hex runs, denylist | fails | rejects |

It also adds a solid light background (a rect plus `background-color`) so a diagram reads on a
dark page; `--check` requires it. When D2 needs a new element or attribute, add it to the
allowlist explicitly, with a negative test that the extension can't load anything (see
`test_d2_elements_pass_with_local_references_only`, `test_no_data_url_of_any_kind` and the
pattern and mask cases in `BYPASSES`).

## Facts and drift

`facts.toml` holds `[[fact]]` tables: `id`, `claim`, `repo`, `path`, `check` and the check's keys.

| `check` | Keys | Passes when |
|---|---|---|
| `exists` | - | the path exists |
| `grep` | `pattern` | the regex is found (multi-line mode) |
| `section-hash` | `heading`, `sha256` | the section under that heading is unchanged |
| `count` | `pattern`, `expected` | the regex matches exactly `expected` times |
| `list-equal` | `kind` (`dirs` / `files`), `expected` | the directory holds exactly those names |

Chapters and the public post cite facts with an HTML comment `fact:<id>`. drift.py fails on
drift (one line per fact, with how to fix it), on a cited id that is not defined, and on a fact
that neither a chapter nor the public post cites (citations are collected from every Markdown file
under `docs/architecture/`). Facts in this repository fail CI; facts in other repositories are
skipped by `--local` and checked by `audit.py`, whose weekly schedule is not set up yet.

## Weekly audit

```sh
python3 tools/arch-doc/audit.py --json /tmp/arch-doc-audit.json   # exit 0 clean, 1 drift, 2 error
python3 tools/arch-doc/build.py --out /tmp/spec --audit /tmp/arch-doc-audit.json
```

- **Path-limited repositories** (the data file's `allowed_paths`, e.g. a private repository
  limited to one folder): read through the GitHub git trees and blobs APIs
  (`gh api --hostname github.com`, with `GH_HOST` and similar overrides dropped), at one pinned
  commit, walking trees by tree SHA only: the root tree's SHA comes from `git/commits/<sha>`,
  each subtree's SHA from its parent listing, and each response's `sha` must equal the one
  requested (a `<commit>:<path>` revspec is never used; a truncated listing stops the audit).
  First the allowed folder's own entry is checked in the tree above it (the root tree,
  listed once; only names and modes are read and nothing from it is written): it must be a plain
  directory (`040000`), never a link, a submodule or a file. Below it, every tree on a fact path
  is listed, and no file content outside the allowed folder is requested.
  An entry with mode `120000` (link) or `160000` (submodule) on or above the path, a malformed
  entry name (empty, `.`, `..`, or with `/`, `\`, or NUL), a response whose `url` is not this
  repo (a redirect), a blob id that is not 40 hex characters (checked before it goes into a request), a blob whose sha differs from its tree entry or whose decoded content does
  not hash to that sha (`sha1("blob <len>\0" + content)`), or any unexpected JSON shape stops the
  audit with `AUDIT ERROR`, exit 2, and nothing is written. The contents API is not used: it follows links. The slug must match
  `owner/name`. A clone is refused for these repositories.
- **Other repositories:** `git clone --depth 1 --filter=blob:none --no-checkout`, a non-cone
  sparse checkout of exactly the fact paths, then checkout. **Limit:** git still downloads the
  tree objects, so every file name of that commit reaches the temporary folder (tested:
  `--filter=tree:0` fetches the trees anyway when the checkout walks them). That is why this mode
  is never used for a path-limited repository. The temporary folder is mode 0700 and is deleted
  at the end. The url must be `https://github.com/<owner>/<repo>` (no option, `ext::`, `file://`,
  ssh or other host; else `AUDIT ERROR`, nothing cloned), and git runs with
  `-c protocol.allow=never -c protocol.https.allow=always` and `--` before the url.
- Then `drift.py` over every fact, a short report (one line per repository with its commit, then
  one line per drifted fact) and a last line `STATUS arch-doc audit <date>: clean | N drift`.
- `--repo NAME=PATH` uses an existing checkout; drift.py still enforces the path limit there.
  `--keep` keeps the fetched copies.
- Errors (a bad `--repo`, a missing file, a fetch or git failure) are one `AUDIT ERROR:` line
  and exit 2, never a traceback.

## Path safety (drift.py and audit.py)

| Layer | Rule |
|---|---|
| Config load, every repo | a fact path is plain and relative: no `.`, `..` or empty segment, no backslash, no absolute or `~` path; else `CONFIG ERROR`, exit 2 |
| Allowed area | `allowed_paths` in the data file; a fact path outside it is refused before anything is read |
| Read time | no symbolic link anywhere in the fact path is followed; the resolved path must be inside the allowed folder (`Path.is_relative_to`); listings skip links |
| Output | an error names only the configured fact path, never a link target or anything outside |
| Known limit | a hard link made by hand in a local checkout (`--repo`, or the local default) cannot be told apart from a normal file. Git cannot store hard links, so a fresh audit is not affected |

**Running it weekly (suggested).** Schedule a fresh agent session once a week with this task, in a
clean checkout of the consuming repo's `main`:

1. `python3 tools/arch-doc/audit.py --json <tmp>/report.json`.
2. Exit 0: report `STATUS arch-doc audit <date>: clean` wherever your agents report status. Stop.
3. Exit 1: on a branch `claude/arch-doc-drift-<date>`, update each chapter the report names, run
   `drift.py --rehash ID` for section-hash, count and list-equal facts (or fix the pattern for
   grep and exists facts), re-run the audit until clean, open a **draft** PR, and post the
   `STATUS` line with the PR link. Never merge it; it takes the normal review.
4. Exit 2: post `BLOCKED arch-doc audit <date>: <error line>`.

## Build profiles

The public profile writes one self-contained `report.html` (plus `meta.toml`) for a Notes-style publishing host,
in the visual language of a plain essay page: a system-font essay column of about 68ch on
plain paper, a kicker, a dek (and a byline only if the data file sets one), a table of contents, `.tbl` tables, and the figures as
pencil sketches on squared-paper panels that break slightly wider. There is no JavaScript at all.
The figures are the `pub-*` diagrams, rendered by `render.py` in the standard D2 sketch look (see
Rendering rules), checked by the sanitiser, then inlined by
`report.inline_svg`: every `style=` attribute becomes a class, and all figure CSS goes into the
page's one head `<style>` (inside inline SVG a `<style>` is entity-decoded, so its CSP hash would
not match). Figure CSS is parsed and scoped, failing closed (`report.scope_css`): only plain
`selector{declarations}` rules; no comment, escape, at-rule (`@keyframes` and `@font-face` included),
pseudo-class or pseudo-element (`:root`, `::after`, ...), `html`, `body`, lone `*`, `content:` or
`url(`; only an allowlist of drawing properties is kept; and every selector is rewritten to
start with the figure's own id, so no rule reaches the page. Also, the light background goes, the
sketch palette becomes the page's colour tokens (so figures recolour in dark mode) and labels use
the standard sans stack. Images in `post.md` stand alone on their line as
`![alt](name.svg "Caption")`: the alt text becomes the figure's `aria-label`, the title its caption.
CI does not render.

Tables stack into one card per row on narrow screens (at most 480px): every cell carries its
column name in a label span that is hidden on wide screens, so no table scrolls sideways on a
phone and wide screens are unchanged; the labels are left out of the reading-time word count.

Figure width classes go by the natural width only (`n` up to 560px, `m` up to 700px, `w` above),
so a tall diagram is never shrunk and its labels stay large. The public page uses industry terms
(orchestrator, lead and worker agents, decision prompts and approval requests, routes, quality
gates); the data file can forbid project-specific terms and still allow a phrase such as "agent harness"
when a word inside it is forbidden (the allowed spellings are taken out of both the casefolded and
the exact pass).

Notes compatibility (Notes standard since its theme selector, 2026-11-16): the page keys its dark
palette on `data-theme="dusk"` and its light one on `data-theme="shore"`, like the essay
(`@media (prefers-color-scheme: dark) { :root:not([data-theme="shore"]) {...} }` and
`:root[data-theme="dusk"] {...}`): Notes' shared theme menu sets that attribute, and Notes refuses a
report that keys on `dark`/`light`. Without the attribute the page follows the reader's system
setting. Both profiles write `reading_minutes` in `meta.toml` (Notes requires it): the visible
words / 230, rounded, from 1 to 240 (`build.reading_minutes`; for the public page the words of
`report.visible_text`, figure labels included). The page uses no `data:` URL and no font file, so
the report CSP Notes derives (`font-src 'self'`, `img-src 'self' data:`) is never violated.

| Profile | Source | Stamp | Lints |
|---|---|---|---|
| `internal` (default) | the README intro and every chapter | "Verified against <repo>@<sha7> on <date>" and the facts-verified-at table | privacy lint, SVG check |
| `public` | `docs/architecture/public/post.md`, an article written for outside readers | "Updated <date>." in the footer; no commit id (`--sha` and `--audit` are refused) | SVG check per figure, the host's report rules, privacy lint, public lint |

The public article is a separate source, not a cut of the chapters. It cites facts with the same
`fact:<id>` comments, so drift.py checks its claims too; a fact counts as cited when any Markdown
file under `docs/architecture/` cites it (chapters, README or the public post). Its first line
is `# <title>` and must equal `public.title` in the data file; title, summary and tags come from
that `public` block.

**Public lint** (`privacy.public_lint`, run over the report's visible text and every non-geometry
attribute value, inline SVG text and `aria-label`s included, joined with and without spaces so
markup can't split a word, and over `meta.toml` without its author line; any hit fails the build). Like the Notes guard, it checks what
a reader sees: each text is read as written, after NFKC, and as rendered plain text
(`privacy.markdown_plain`: HTML entities decoded, backslash escapes dropped, link syntax reduced to
its text, `*`, `_`, `` ` `` and `~` markers removed), and words are matched after casefolding. So `Zo**r**bot`, `&#36;450`,
`\$450` and `HARNESS` are all caught. The privacy lint also runs again on the rendered text of
`body.md` and `meta.toml`.

| Finds | Example it refuses |
|---|---|
| a file name with a code or data extension (`.md`, `.py`, `.json`, `.toml`, `.yml`, `.sh`, `.d2`, `.mmd`, ...) | `notes.toml` |
| a slash-joined token: a repository slug, a file path, a folder like `tools/` | `owner/name`, `docs/` |
| a hex run of 7 or more characters with a digit in it (a commit id) | `1a2b3c4` |
| an amount: `$`, `€`, `£` or `¥` and digits, or digits with a currency code or word, or a code before digits | `$12`, `€450`, `450 USD`, `USD 450` |
| a forbidden word: `public.forbidden_words`, `public.forbidden_words_exact`, and every repository and organisation name in `repos` and `audit`, in any case (once with case, once casefolded); the exact spellings in `public.allowed_words_exact` (a product name that contains a repository slug) are taken out before the casefolded pass | an internal zorname, a repository name in any case |

The consuming repo can set `public.forbidden_words` for its own project-specific terms. CI builds both profiles.

## Build output (internal profile)

`build.py` strips every HTML comment and tag outside code until nothing changes (Notes shows raw
HTML as text; a fact marker is removed in place, with the space or line break before it), turns
every link form into plain text (inline, reference-style with their definitions, autolinks; a
repo path becomes `code`), rewrites images (inline, titled or reference-style) to plain
lower-case `.svg` file names, copies those SVGs without their header, writes `meta.toml` with `status = "draft"`
and never an owner approval date, fills the appendix's "facts verified at" table (this repo's
commit; for the others the `--audit` report, else "not yet audited (unverified)"), adds
"Verified against <repo>@<sha7> on <date>", then runs the
privacy lint over everything it wrote (the `author` line is the one place a name may appear).
