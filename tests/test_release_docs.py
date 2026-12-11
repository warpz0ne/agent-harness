"""Release-facing docs stay in step with the release (stdlib + pytest)."""
import pathlib, re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def latest_version():
    m = re.search(r"^## (v\d+\.\d+\.\d+)", read("CHANGELOG.md"), re.M)
    assert m, "CHANGELOG.md has no release entry"
    return m.group(1)


def test_changelog_leads_with_v0_7_0():
    s = read("CHANGELOG.md")
    assert latest_version() == "v0.7.0"
    assert s.index("## Unreleased") < s.index("## v0.7.0")
    assert s[s.index("## Unreleased") + len("## Unreleased"):s.index("## v0.7.0")].strip() == ""
    top = s[s.index("## v0.7.0"):s.index("## v0.6.1")]
    for x in ("Contract change", "none", "Migration notes", "@v0.7.0", "project-ci.yml", "routing-file",
              "review-routing.json", "vendor-timeout"):
        assert x in top, x
    for x in ("planned", "no tag until merged", "merged and tagged"):
        assert x not in top, x
    assert read("contracts.json").strip() == '{"harness_rules": "1.1"}'


def test_changelog_keeps_v0_6_1():
    s = read("CHANGELOG.md")
    top = s[s.index("## v0.6.1"):s.index("## v0.6.0")]
    for x in ("Contract change", "none", "Migration notes", "@v0.6.1", "project-ci.yml", "op-xai-ref",
              "credit fallback"):
        assert x in top, x


def test_changelog_keeps_v0_6_0():
    s = read("CHANGELOG.md")
    top = s[s.index("## v0.6.0"):s.index("## v0.5.0")]
    for x in ("Contract change", "harness_rules 1.1", "Migration notes", "@v0.6.0", "agents_merge_on_green",
              "project-ci.yml", "tools/merge-gate", "tools/shard-run", "docs/app-ui.md"):
        assert x in top, x


def test_changelog_keeps_v0_5_0_optional_links():
    s = read("CHANGELOG.md")
    top = s[s.index("## v0.5.0"):s.index("## v0.4.0")]
    for x in ("Contract change", "harness_rules 1.0 introduced", "agents.yml", "stable", "routing",
              "tools/agents-config", "tools/memory-flush-check", "owner-memory-contract", "Migration notes"):
        assert x in top, x


def test_changelog_keeps_v0_4_0_split():
    s = read("CHANGELOG.md")
    top = s[s.index("## v0.4.0"):s.index("## v0.3.5")]
    for x in ("BREAKING", "agent-project-template v1.0.0", "personal-memory-kit v1.0.0", "agent-harness",
              "project-ci.yml", "kit_check.py", "close-outside-prs", "Migration notes"):
        assert x in top, x


def test_readme_pins_the_latest_release():
    v = latest_version()
    refs = re.findall(r"v\d+\.\d+\.\d+", read("README.md"))
    assert refs and set(refs) == {v}, refs
    assert "git submodule add -b stable https://github.com/warpz0ne/agent-harness .kit/harness" in read("README.md")


def test_no_overlays_or_old_paths_in_docs():
    for rel in ("README.md", "AGENTS.base.md", "AGENTS.md", "CONTRIBUTING.md", "SECURITY.md", "NOTICE", "CLAUDE.md",
                "adapters/claude-code.md", "adapters/codex.md", "adapters/gemini-cli.md", "adapters/generic.md"):
        s = read(rel)
        for bad in ("AGENTS.local.md", "README.local.md", "personal-agent-harness", "project-template/",
                    "personal-memory/", "tools/upstream", "publisher", "(harness/", " harness/"):
            assert bad not in s, (rel, bad)
    base = read("AGENTS.base.md")
    assert "then your project's `AGENTS.md`" in base
    assert "The safety core is unconditional" in base and "harness.memory_rules" in base


def test_reusable_workflow_shape():
    s = read(".github/workflows/project-ci.yml")
    for x in ("workflow_call", "ci-ok", "timeout-minutes: 30", "contents: read", "persist-credentials: false",
              "submodules: recursive", "kit_check.py", "test_cmd", "lint_cmd", "python_version", "node_version",
              "Secret scan (gitleaks)", "sha256sum --check", "fetch-depth: 0",
              ".kit/template/tools/model-guard/model_guard.py"):
        assert x in s, x


def test_reusable_workflow_has_no_off_switch_and_no_silent_skip():
    s = read(".github/workflows/project-ci.yml")
    for bad in ("require_kit", "model_guard:", "skipping", "inputs.model_guard", "continue-on-error"):
        assert bad not in s, bad
    assert "inputs.require" not in s
    assert "is missing although .kit/template is pinned" in s and "exit 1" in s


def test_reusable_workflow_usage_comment_and_readme_name_the_current_release_and_status():
    v = latest_version()
    refs = re.findall(r"project-ci\.yml@(v\d+\.\d+\.\d+)", read(".github/workflows/project-ci.yml"))
    assert refs and set(refs) == {v}, refs
    readme = read("README.md")
    assert "`ci / ci-ok`" in readme and "plain name `ci-ok`" in readme


import pytest


def test_gitleaks_checksum_is_a_real_digest():
    m = re.search(r"GITLEAKS_SHA256: '([^']*)'", read(".github/workflows/project-ci.yml"))
    assert m and re.fullmatch(r"[0-9a-f]{64}", m.group(1))


def test_outside_pr_closer_exempts_the_bot():
    assert "github.event.pull_request.user.login != 'warpz0ne-harness-bot[bot]'" in read(".github/workflows/close-outside-prs.yml")
