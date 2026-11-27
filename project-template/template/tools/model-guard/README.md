# model-guard

A small tool that catches retired or deprecated Claude model IDs in code and config before they
cause failed API calls. A call to a retired model ID fails at run time with `not_found_error`, often
in a script that runs rarely, so every project made from this template runs this guard in CI
(rules/quality-and-review.md rule 6).

- `retired-claude-models.txt`: the list, from Anthropic's
  [model deprecations page](https://platform.claude.com/docs/en/about-claude/model-deprecations), with a "Last refreshed" date.
- `python3 tools/model-guard/model_guard.py [PATH ...]` exits 1 on a match and prints only `path:line: model-id`.
  With no path it scans the current folder.
- `python3 tools/model-guard/model_guard.py --check-source` fetches the public page (no API key) and
  exits 2 when the list is out of date.
- `model-guard: allow` on a line skips it.
- Local skips (none by default): folders or files the guard must never read, such as private folders or a
  local secret store. Set `MODEL_GUARD_SKIP_DIRS` / `MODEL_GUARD_SKIP_FILES` (comma-separated), or keep them in
  your own `.model-guard.json` (`{"skip_dirs": [...], "skip_files": [...]}`; or `--config FILE`,
  `$MODEL_GUARD_CONFIG`). A name matches anywhere; an entry with `/` matches one path. A bad config exits 2,
  and so does a config that is a symbolic link or sits under one (it is read through no-follow descriptors).
- Symbolic links (files or folders) are never followed or read: folders are walked and files read through no-follow descriptors. A named path with a `..` segment is refused, and every folder on a named path, top-level one included, must be a real folder.
- Tests: `tests/test_model_guard.py` (offline). CI: `.github/workflows/model-guard.yml` runs the tests
  and the scan on every pull request and push to main, and `--check-source` weekly (Mondays 13:17 UTC).

Option, not used: `GET /v1/models` lists the models a key can call and uses no tokens, but needs the API key.
