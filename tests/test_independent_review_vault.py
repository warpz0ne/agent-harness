"""Executes tools/independent-review/run.sh with stub git/gh/op on PATH (no network, no real keys).

The vault and item names come only from the environment (REVIEW_OP_VAULT, REVIEW_OP_ITEM_OPENAI,
REVIEW_OP_ITEM_GEMINI); none has a default. An unset or bad value exits 2 before
any git, gh or op call. Valid values reach `op read op://<vault>/<item>/credential`. No file of the review tooling may
hard-code a vault or an item name.
"""
import os, pathlib, re, stat, subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUN_SH = ROOT / "tools/independent-review/run.sh"

GOOD = {"REVIEW_OP_VAULT": "example-vault", "REVIEW_OP_ITEM_OPENAI": "example-openai-item",
        "REVIEW_OP_ITEM_GEMINI": "example-gemini-item"}


def _stubs(op_fails):
    return {
        "git": 'echo "git $*" >> "$STUB_LOG"\ncase "$*" in *rev-parse*) echo 0000000;; esac\nexit 0\n',
        "gh": 'echo "gh $*" >> "$STUB_LOG"\necho stub\nexit 0\n',
        "op": 'echo "op $*" >> "$STUB_LOG"\n' + ("exit 1\n" if op_fails else 'echo stub-secret\n'),
        # Reached only when every op read succeeds (op_fails False).
        "python3": 'echo "python3 $*" >> "$STUB_LOG"\nexit 0\n',
    }


def _run(tmp_path, env_extra, op_fails=True):
    bindir = tmp_path / "bin"; bindir.mkdir()
    for name, body in _stubs(op_fails).items():
        f = bindir / name
        f.write_text("#!/bin/bash\n" + body)
        f.chmod(f.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "calls.log"; log.write_text("")
    env = {"PATH": f"{bindir}:{os.environ.get('PATH', '/usr/bin:/bin')}", "STUB_LOG": str(log),
           "HOME": str(tmp_path), **env_extra}
    p = subprocess.run(["bash", str(RUN_SH), "example-org/repo-a", "1"], env=env,
                       capture_output=True, text=True, timeout=30)
    return p, log.read_text().splitlines()


@pytest.mark.parametrize("vault", ["a/b", "x y", "../v", "v;rm", "v$(id)", "v\nw"])
def test_bad_vault_exits_2_before_any_call(tmp_path, vault):
    p, calls = _run(tmp_path, dict(GOOD, REVIEW_OP_VAULT=vault))
    assert p.returncode == 2
    assert "bad REVIEW_OP_VAULT" in p.stderr
    assert calls == []  # no git, gh or op was run


@pytest.mark.parametrize("var", ["REVIEW_OP_ITEM_OPENAI", "REVIEW_OP_ITEM_GEMINI"])
def test_bad_item_exits_2_before_any_call(tmp_path, var):
    p, calls = _run(tmp_path, dict(GOOD, **{var: "a/b"}))
    assert p.returncode == 2 and f"bad {var}" in p.stderr
    assert calls == []


@pytest.mark.parametrize("missing", sorted(GOOD))
@pytest.mark.parametrize("how", ["unset", "empty"])
def test_unset_names_have_no_default(tmp_path, missing, how):
    env = {k: v for k, v in GOOD.items() if k != missing}
    if how == "empty":
        env[missing] = ""
    p, calls = _run(tmp_path, env)
    assert p.returncode == 2
    assert f"{missing} is not set" in p.stderr and "no default" in p.stderr
    assert calls == []  # fails before any git, gh or op call


def test_valid_names_reach_op_read(tmp_path):
    p, calls = _run(tmp_path, GOOD)
    assert p.returncode == 1  # op stub failed -> set -e stopped the script
    ops = [c for c in calls if c.startswith("op ")]
    assert ops == ["op read op://example-vault/example-openai-item/credential"]
    assert calls[-1] == ops[0]  # nothing (gemini read, python3) ran after the first op call
    assert not any(c.startswith("python3") for c in calls)


def test_only_the_two_required_keys_are_read(tmp_path):
    p, calls = _run(tmp_path, GOOD, op_fails=False)
    assert p.returncode == 0, p.stderr
    ops = [c for c in calls if c.startswith("op ")]
    assert ops == ["op read op://example-vault/example-openai-item/credential",
                   "op read op://example-vault/example-gemini-item/credential"]
    assert any(c.startswith("python3") for c in calls)


def test_an_xai_item_name_is_refused_loudly_before_any_call(tmp_path):
    p, calls = _run(tmp_path, dict(GOOD, REVIEW_OP_ITEM_XAI="example-xai-item"), op_fails=False)
    assert p.returncode == 2
    assert "REVIEW_OP_ITEM_XAI is no longer supported" in p.stderr and "no fallback vendor" in p.stderr
    assert calls == []


def test_a_failed_key_read_is_not_swallowed():
    text = RUN_SH.read_text()
    assert "2>/dev/null || true" not in text and "XAI" not in text.replace("REVIEW_OP_ITEM_XAI", "")


# ---- no vault or item name is hard-coded anywhere in the review tooling -----------------------------------------
TOOLING = [ROOT / ".github/actions/independent-review/action.yml", ROOT / ".github/actions/independent-review/README.md",
           ROOT / ".github/scripts/independent_review.py", ROOT / ".github/scripts/review_shadow.py",
           *sorted((ROOT / "tools/independent-review").glob("*")), ROOT / "tools/gh-app-token/gh-app-token"]


def test_no_vault_or_item_name_is_hard_coded():
    refs = re.compile(r"op://([^\s\"'`)]*)")
    for path in TOOLING:
        if not path.is_file():
            continue
        text = path.read_text()
        for m in refs.finditer(text):
            # Only placeholders (<vault>/<item>, $VAULT/$ITEM, ${{ ... }}) may follow op://, never a real name.
            assert m.group(1).startswith(("$", "<")), f"{path.name}: hard-coded reference op://{m.group(1)}"


def test_run_sh_has_no_default_vault_or_items():
    text = RUN_SH.read_text()
    assert not re.search(r"REVIEW_OP_VAULT:-[^}]", text) and not re.search(r"REVIEW_OP_ITEM_\w+:-[^}]", text)
    for name in ("openai-api-key", "gemini-api-key", "grok-xai-api-key"):
        assert name not in text
