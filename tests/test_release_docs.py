"""Release-facing docs stay in step with the release (stdlib + pytest)."""
import pathlib, re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def latest_version():
    m = re.search(r"^## (v\d+\.\d+\.\d+)", read("CHANGELOG.md"), re.M)
    assert m, "CHANGELOG.md has no release entry"
    return m.group(1)


def test_changelog_leads_with_v0_5_0_optional_links():
    s = read("CHANGELOG.md")
    assert latest_version() == "v0.5.0"
    top = s[s.index("## v0.5.0"):s.index("## v0.4.0")]
    for x in ("Contract change", "harness_rules 1.0 introduced", "agents.yml", "stable", "routing",
              "tools/agents-config", "tools/memory-flush-check", "owner-memory-contract", "Migration notes"):
        assert x in top, x
    assert read("contracts.json").strip() == '{"harness_rules": "1.0"}'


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
              "require_kit", "model_guard", ".kit/template/tools/model-guard/model_guard.py"):
        assert x in s, x


def test_outside_pr_closer_exempts_the_bot():
    assert "github.event.pull_request.user.login != 'warpz0ne-harness-bot[bot]'" in read(".github/workflows/close-outside-prs.yml")
