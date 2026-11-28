"""tools/upstream: update.sh, drift_check.py and upstream.py against a fake upstream and a fake consumer repo.

Shipped with the project-template kind so every consuming repo runs these tests on its own copy of tools/upstream
(this file sits at tools/upstream/tests/ there). Everything runs offline in temporary directories (UPSTREAM_URL
points at a local git repo). Needs pytest and git; the Copier test also needs copier (skipped without it).
"""
import json, os, pathlib, shutil, subprocess, sys
import pytest

sys.dont_write_bytecode = True                   # never leave __pycache__ next to the consumer's tools


def _tools():
    """tools/upstream: $UPSTREAM_TOOLS, else this file's parent folder (a consumer), else the nearest
    tools/upstream above it (the kit, or a repo that keeps the template under template/)."""
    if os.environ.get("UPSTREAM_TOOLS"):
        return pathlib.Path(os.environ["UPSTREAM_TOOLS"]).resolve()
    here = pathlib.Path(__file__).resolve().parent.parent
    if (here / "upstream.py").is_file():
        return here
    for d in here.parents:                       # a repo that keeps the template under template/, or the kit
        if (d / "tools" / "upstream" / "upstream.py").is_file():
            return d / "tools" / "upstream"
    return None


TOOLS = _tools()
if TOOLS is None:
    pytest.skip("tools/upstream not found next to these tests or above them; set UPSTREAM_TOOLS", allow_module_level=True)
sys.path.insert(0, str(TOOLS))
import upstream as up            # noqa: E402
import update as upd             # noqa: E402

# Timestamps built from parts, so no literal calendar date sits in a shipped file.
Y_FAR, Y_PAST = "2099", "2000"
FUTURE, PAST = Y_FAR + "-01-01T00:00:00Z", Y_PAST + "-01-01T00:00:00Z"


def sh(cwd, *args, ok=True, env=None):
    r = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, env=env)
    if ok and r.returncode:
        raise AssertionError(f"{args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


def git(cwd, *args, ok=True):
    return sh(cwd, "git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main",
              *args, ok=ok)


def write(base, rel, text):
    p = pathlib.Path(base, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def release(repo, tag, files, remove=(), manifest=True):
    for rel in remove:
        pathlib.Path(repo, rel).unlink()
    for rel, text in files.items():
        write(repo, rel, text)
    if manifest:
        pathlib.Path(repo, up.MANIFEST_NAME).write_bytes(up.dump_manifest(up.build_manifest(repo)))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", tag)
    git(repo, "tag", "-a", tag, "-m", tag)
    return git(repo, "rev-parse", "HEAD").stdout.strip()


KIT_TOOLS = ("update.sh", "update.py", "upstream.py", "drift_check.py", "manifest.py")


def install_kit_tools(consumer):
    """Copy only the kit's own tool files into the fake consumer. Never the whole folder: in a consuming repo TOOLS is
    that repo's tools/upstream/, which may hold its own post-update hook or other overlay files that would run here."""
    dst = consumer / "tools" / "upstream"
    dst.mkdir(parents=True)
    for name in KIT_TOOLS:
        if (TOOLS / name).is_file():
            shutil.copy2(TOOLS / name, dst / name)
    assert (dst / "update.py").is_file() and (dst / "upstream.py").is_file()


@pytest.fixture
def world(tmp_path, monkeypatch):
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q")
    c1 = release(upstream, "v0.1.0", {
        "personal-memory/framework/tools/a.py": "A = 1\n",
        "personal-memory/framework/b.md": "old doc\n",
        "personal-memory/data/FACTS.jsonl": "",
        "harness/AGENTS.base.md": "rules\n",
        "project-template/template/rules/x.md": "x\n",
    })
    c2 = release(upstream, "v0.2.0", {"personal-memory/framework/tools/a.py": "A = 2\n",
                                       "personal-memory/framework/c.md": "new doc\n"},
                 remove=["personal-memory/framework/b.md"])
    git(upstream, "tag", "v0.3.0-rc1", "HEAD")                      # pre-release: never picked
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    git(consumer, "init", "-q")
    install_kit_tools(consumer)
    write(consumer, "data/FACTS.jsonl", '{"private": "overlay"}\n')
    git(consumer, "add", "-A")
    git(consumer, "commit", "-qm", "overlay")
    monkeypatch.setenv("UPSTREAM_URL", str(upstream))
    monkeypatch.delenv("UPSTREAM_NOW", raising=False)
    return {"up": upstream, "c": consumer, "c1": c1, "c2": c2}


def update(consumer, *args):
    return sh(consumer, "bash", "tools/upstream/update.sh", *args, ok=False)


def drift(consumer, *args):
    return sh(consumer, sys.executable, "tools/upstream/drift_check.py", *args, ok=False)


def pin(consumer):
    return json.loads(pathlib.Path(consumer, ".upstream.json").read_text())


def adopt_v1(w):
    r = update(w["c"], "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 0, r.stderr
    return r


# ---------- manifest ----------

def test_manifest_maps_kinds_to_consumer_paths(world):
    m = up.build_manifest(world["up"])
    assert set(m["kinds"]["personal-memory"]["files"]) == {"framework/tools/a.py", "framework/c.md"}
    assert set(m["kinds"]["harness"]["files"]) == {"AGENTS.base.md"}
    assert set(m["kinds"]["project-template"]["files"]) == {"template/rules/x.md"}
    assert "data/FACTS.jsonl" not in m["kinds"]["personal-memory"]["files"]


def test_manifest_refuses_local_overlay_names(tmp_path):
    write(tmp_path, "harness/AGENTS.base.md", "rules\n")
    assert set(up.build_manifest(tmp_path)["kinds"]["harness"]["files"]) == {"AGENTS.base.md"}
    for rel in ("harness/AGENTS.local.md", "harness/tools/x/README.local.md", "personal-memory/data/y.local.json"):
        write(tmp_path, rel, "local\n")
        with pytest.raises(up.UpstreamError, match="reserved for consumer overlays"):
            up.build_manifest(tmp_path)
        pathlib.Path(tmp_path, rel).unlink()
    assert not up.is_local_overlay("harness/local.md") and not up.is_local_overlay("harness/x.locale.md")


def test_harness_overlay_files_survive_updates(world):
    c = world["c"]
    write(c, "AGENTS.local.md", "local rules\n")
    write(c, "README.local.md", "local front page\n")
    git(c, "add", "-A")
    git(c, "commit", "-qm", "local overlay")
    r = update(c, "v0.2.0", "--init", "harness")
    assert r.returncode == 0, r.stderr
    assert (c / "AGENTS.base.md").read_text() == "rules\n"
    release(world["up"], "v0.4.0", {"harness/AGENTS.base.md": "rules v4\nload AGENTS.local.md\n"})
    r = update(c, "v0.4.0")
    assert r.returncode == 0, r.stderr
    assert (c / "AGENTS.base.md").read_text() == "rules v4\nload AGENTS.local.md\n"
    assert (c / "AGENTS.local.md").read_text() == "local rules\n"
    assert (c / "README.local.md").read_text() == "local front page\n"
    assert "AGENTS.local.md" not in pin(c)["paths"] and pin(c)["exceptions"] == []
    assert drift(c).returncode == 0


def test_highest_stable_tag_ignores_prereleases(world):
    assert upd.highest_stable(["v0.2.0", "v0.10.0", "v0.3.0-rc1", "v1.0", "main"]) == "v0.10.0"
    r = update(world["c"], "--latest")
    assert r.returncode == 0 and r.stdout.strip() == "v0.2.0"


# ---------- round trip ----------

def test_round_trip_v010_to_v020(world):
    c = world["c"]
    adopt_v1(world)
    assert git(c, "branch", "--show-current").stdout.strip() == "upstream/v0.1.0"
    assert (c / "framework/b.md").read_text() == "old doc\n"
    assert (c / "data/FACTS.jsonl").read_text() == '{"private": "overlay"}\n'      # overlay untouched
    assert drift(c).returncode == 0
    r = update(c, "v0.2.0")
    assert r.returncode == 0, r.stderr
    p = pin(c)
    assert p["tag"] == "v0.2.0" and p["commit"] == world["c2"] and p["repo"] == "warpz0ne/personal-agent-harness"
    assert p["paths"] == ["framework/c.md", "framework/tools/a.py"] and p["exceptions"] == []
    assert p["manifest_sha256"] == up.sha256_file(".upstream-manifest.json", root=c)
    assert not (c / "framework/b.md").exists() and (c / "framework/tools/a.py").read_text() == "A = 2\n"
    assert git(c, "status", "--porcelain").stdout == ""
    assert "upgrade to v0.2.0" in git(c, "log", "-1", "--format=%B").stdout
    assert drift(c).returncode == 0
    assert drift(c, "--verify-remote").returncode == 0
    assert update(c, "v0.2.0").returncode == 0                                # same tag: no-op


def test_drift_fails_on_modified_file_then_exception_passes_then_expires(world, monkeypatch):
    c = world["c"]
    adopt_v1(world)
    assert update(c, "v0.2.0").returncode == 0
    write(c, "framework/tools/a.py", "A = 'emergency fix'\n")
    r = drift(c)
    assert r.returncode == 1 and "framework/tools/a.py: differs from upstream v0.2.0" in r.stdout
    p = pin(c)
    p["exceptions"] = [{"path": "framework/tools/a.py", "sha256": up.sha256_file("framework/tools/a.py", root=c),
                        "expires": FUTURE, "reason": "emergency fix, upstream within 7 days"}]
    (c / ".upstream.json").write_text(json.dumps(p, indent=2) + "\n")
    r = drift(c)
    assert r.returncode == 0, r.stdout
    monkeypatch.setenv("UPSTREAM_NOW", Y_FAR + "-01-02T00:00:00Z")
    r = drift(c)
    assert r.returncode == 1 and "exception expired" in r.stdout
    monkeypatch.delenv("UPSTREAM_NOW")
    write(c, "framework/tools/a.py", "A = 'another edit'\n")                  # exception covers other bytes
    r = drift(c)
    assert r.returncode == 1 and "differs from the sha256 its exception covers" in r.stdout


def test_drift_fails_on_missing_file_conflict_markers_and_rej(world):
    c = world["c"]
    adopt_v1(world)
    (c / "framework/b.md").unlink()
    assert "upstream-owned file is missing" in drift(c).stdout
    git(c, "checkout", "--", "framework/b.md")
    write(c, "framework/b.md", "<<<<<<< local\nx\n=======\ny\n>>>>>>> upstream\n")
    assert "conflict markers" in drift(c).stdout
    git(c, "checkout", "--", "framework/b.md")
    write(c, "notes.md.rej", "leftover\n")
    r = drift(c)
    assert r.returncode == 1 and "leftover rej file" in r.stdout


def test_drift_fails_on_tampered_manifest_copy_and_moved_tag(world):
    c, u = world["c"], world["up"]
    adopt_v1(world)
    m = c / ".upstream-manifest.json"
    m.write_text(m.read_text().replace("old doc", "x") + " ")
    assert "does not match manifest_sha256" in drift(c).stdout
    git(c, "checkout", "--", ".upstream-manifest.json")
    write(u, "README.md", "moved\n")
    git(u, "add", "-A"); git(u, "commit", "-qm", "moved")
    git(u, "tag", "-f", "-a", "v0.1.0", "-m", "moved")
    r = drift(c, "--verify-remote")
    assert r.returncode == 1 and "moved tag" in r.stdout


def test_exception_kept_across_update_and_dropped_once_upstreamed(world):
    c, u = world["c"], world["up"]
    adopt_v1(world)
    write(c, "framework/b.md", "fixed doc\n")
    p = pin(c)
    p["exceptions"] = [{"path": "framework/b.md", "sha256": up.sha256_file("framework/b.md", root=c),
                        "expires": FUTURE, "reason": "fix"}]
    (c / ".upstream.json").write_text(json.dumps(p, indent=2) + "\n")
    git(c, "add", "-A"); git(c, "commit", "-qm", "emergency fix")
    # v0.2.0 removes b.md upstream: the file leaves and so does its exception
    assert update(c, "v0.2.0").returncode == 0
    assert pin(c)["exceptions"] == [] and not (c / "framework/b.md").exists()
    # a fix on a.py that v0.2.1 upstreams verbatim
    write(c, "framework/tools/a.py", "A = 3\n")
    p = pin(c)
    p["exceptions"] = [{"path": "framework/tools/a.py", "sha256": up.sha256_file("framework/tools/a.py", root=c),
                        "expires": FUTURE, "reason": "fix"}]
    (c / ".upstream.json").write_text(json.dumps(p, indent=2) + "\n")
    git(c, "add", "-A"); git(c, "commit", "-qm", "emergency fix 2")
    release(u, "v0.2.1", {"personal-memory/framework/c.md": "newer doc\n"})
    r = update(c, "v0.2.1")
    assert r.returncode == 0, r.stderr
    assert pin(c)["exceptions"][0]["path"] == "framework/tools/a.py"          # still a local fix: kept
    assert (c / "framework/tools/a.py").read_text() == "A = 3\n" and drift(c).returncode == 0
    release(u, "v0.2.2", {"personal-memory/framework/tools/a.py": "A = 3\n"})
    r = update(c, "v0.2.2")
    assert r.returncode == 0 and pin(c)["exceptions"] == [] and "exception dropped" in r.stderr
    assert drift(c).returncode == 0


# ---------- refusals and all-or-nothing ----------

def _state(c):
    return (git(c, "branch", "--show-current").stdout, git(c, "rev-parse", "HEAD").stdout,
            git(c, "status", "--porcelain").stdout, git(c, "branch", "--list").stdout)


def test_refuses_dirty_tree_branches_and_missing_init(world):
    c = world["c"]
    assert update(c, "v0.1.0").returncode == 2                                 # no pin, no --init
    assert update(c, "main", "--init", "harness").returncode == 2              # never a branch
    write(c, "scratch.txt", "x")
    before = _state(c)
    r = update(c, "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 2 and "not clean" in r.stderr and _state(c) == before


def test_refuses_tag_without_manifest_or_with_wrong_manifest(world):
    c, u = world["c"], world["up"]
    release(u, "v0.2.5", {"personal-memory/framework/d.md": "d\n"}, manifest=False)   # stale manifest
    before = _state(c)
    r = update(c, "v0.2.5", "--init", "personal-memory")
    assert r.returncode == 2 and "does not match the tagged files" in r.stderr and _state(c) == before
    r = update(c, "v0.2.0", "--init", "personal-memory", "--expect-commit", "0" * 40)
    assert r.returncode == 2 and "moved tag" in r.stderr and _state(c) == before


def test_collision_is_all_or_nothing_unless_conflicts_allowed(world):
    c = world["c"]
    write(c, "framework/b.md", "my own file\n")
    git(c, "add", "-A"); git(c, "commit", "-qm", "local")
    before = _state(c)
    r = update(c, "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 1 and "differs from the new upstream file" in r.stderr
    assert _state(c) == before and not (c / ".upstream.json").exists()
    r = update(c, "v0.1.0", "--init", "personal-memory", "--allow-conflicts")
    assert r.returncode == 3
    assert "<<<<<<< local" in (c / "framework/b.md").read_text()
    assert git(c, "status", "--porcelain").stdout == ""
    assert drift(c).returncode == 1                                             # CI fails until resolved


def test_failing_post_update_hook_rolls_back(world):
    c = world["c"]
    hook = c / "tools/upstream/post-update"
    hook.write_text("#!/bin/sh\necho regenerate; exit 7\n"); hook.chmod(0o755)
    git(c, "add", "-A"); git(c, "commit", "-qm", "hook")
    before = _state(c)
    r = update(c, "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 1 and "post-update failed" in r.stderr and _state(c) == before
    assert not (c / "framework").exists()


def test_symlinked_directory_is_refused_and_outside_untouched(world, tmp_path):
    c = world["c"]
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("mine\n")
    os.symlink(outside, c / "framework")
    git(c, "add", "-A"); git(c, "commit", "-qm", "link")
    before = _state(c)
    r = update(c, "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 2 and "symbolic link" in r.stderr and _state(c) == before
    assert sorted(os.listdir(outside)) == ["keep.txt"]
    for bad in ("../x", "/etc/x", "a/../b", ".git/config", ""):
        with pytest.raises(up.UpstreamError):
            up.safe_path(str(c), bad)


def test_writes_never_follow_a_link_that_appears_after_the_check(world, tmp_path):
    """safe_path runs when the plan is made; a link planted later (at the file or any folder on its path) still
    cannot be written, removed or restored through: every Txn step walks the path with O_NOFOLLOW."""
    c = world["c"]
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "target.txt").write_text("outside\n")
    txn = upd.Txn(str(c))
    write(c, "f.txt", "orig\n")
    os.symlink(outside / "target.txt", c / "link.txt")
    with pytest.raises(OSError):                                    # the leaf is a link
        txn._put("link.txt", b"x", None)
    (c / "d").symlink_to(outside)
    with pytest.raises(OSError):                                    # a folder on the path is a link
        txn._put("d/new.txt", b"x", None)
    with pytest.raises(up.UpstreamError, match="symbolic link"):    # and the journal's own check refuses both
        txn.write("d/new.txt", b"x")
    with pytest.raises(OSError):
        txn._parent_fd("d/target.txt")
    assert sorted(os.listdir(outside)) == ["target.txt"] and (outside / "target.txt").read_text() == "outside\n"
    txn.write("f.txt", b"new\n")                                   # journaled, then swapped for a link
    (c / "f.txt").unlink()
    os.symlink(outside / "target.txt", c / "f.txt")
    txn.rollback()
    assert (outside / "target.txt").read_text() == "outside\n"
    assert not os.path.islink(c / "f.txt") and (c / "f.txt").read_text() == "orig\n"
    with pytest.raises(up.UpstreamError, match="symbolic link"):    # nor is a link removed or read through
        upd.Txn(str(c)).remove("link.txt")
    assert os.path.islink(c / "link.txt") and (outside / "target.txt").read_text() == "outside\n"


def test_overlay_paths_are_never_written_or_checked(world):
    c = world["c"]
    write(c, "AGENTS.base.md", "my own rulebook\n")                 # collides with the harness kind's file
    git(c, "add", "-A"); git(c, "commit", "-qm", "own rules")
    r = update(c, "v0.2.0", "--init", "harness")
    assert r.returncode == 1 and "AGENTS.base.md: a local file differs" in r.stderr
    r = update(c, "v0.2.0", "--init", "harness", "--overlay", "AGENTS.base.md")
    assert r.returncode == 0, r.stderr
    p = pin(c)
    assert p["overlay"] == ["AGENTS.base.md"] and "AGENTS.base.md" not in p["paths"] and p["exceptions"] == []
    assert (c / "AGENTS.base.md").read_text() == "my own rulebook\n"
    assert drift(c).returncode == 0
    write(c, "AGENTS.base.md", "edited again\n")
    git(c, "commit", "-qam", "edit")
    assert drift(c).returncode == 0                                   # no exception needed, ever
    release(world["up"], "v0.4.0", {"harness/AGENTS.base.md": "rules v4\n", "harness/docs/x.md": "x\n"})
    r = update(c, "v0.4.0")
    assert r.returncode == 0, r.stderr
    assert (c / "AGENTS.base.md").read_text() == "edited again\n" and (c / "docs/x.md").read_text() == "x\n"
    assert pin(c)["overlay"] == ["AGENTS.base.md"] and drift(c).returncode == 0


def test_overlay_pin_validation():
    good = {"repo": "o/r", "tag": "v1.2.3", "commit": "a" * 40, "manifest_sha256": "b" * 64, "kind": "harness",
            "mechanism": "vendor", "paths": ["x"], "exceptions": [], "overlay": ["README.md"]}
    up.validate_pin(good)
    for bad in (["x"], ["a", "a"], ["../y"], [".upstream.json"], "README.md", [1]):
        with pytest.raises(up.UpstreamError):
            up.validate_pin(dict(good, overlay=bad))
    with pytest.raises(up.UpstreamError, match="not an upstream-owned path"):    # no exception for an overlay path
        up.validate_pin(dict(good, exceptions=[{"path": "README.md", "sha256": "c", "expires": FUTURE, "reason": "r"}]))


def test_marking_a_path_overlay_by_hand_passes_drift(world):
    c = world["c"]
    adopt_v1(world)
    git(c, "switch", "-q", "-c", "work")
    p = pin(c)
    p["paths"].remove("framework/b.md")
    p["overlay"] = ["framework/b.md"]
    (c / ".upstream.json").write_text(json.dumps(p, indent=2) + "\n")
    write(c, "framework/b.md", "now mine\n")
    git(c, "commit", "-qam", "b.md is overlay")
    assert drift(c).returncode == 0


def test_failed_update_restores_ignored_files(world):
    c = world["c"]
    write(c, ".gitignore", "framework/b.md\n")
    git(c, "add", "-A"); git(c, "commit", "-qm", "ignore b.md")
    adopt_v1(world)                                             # b.md written and force-added although git ignores it
    assert (c / "framework/b.md").exists() and "framework/b.md" in git(c, "ls-files").stdout
    hook = c / "tools/upstream/post-update"
    hook.write_text("#!/bin/sh\nexit 1\n"); hook.chmod(0o755)
    git(c, "add", "-A"); git(c, "commit", "-qm", "hook")
    r = update(c, "v0.2.0")                                      # v0.2.0 deletes b.md, then the hook fails
    assert r.returncode == 1
    assert (c / "framework/b.md").read_text() == "old doc\n"        # the ignored file came back
    assert (c / "framework/tools/a.py").read_text() == "A = 1\n" and not (c / "framework/c.md").exists()


def test_pin_validation():
    good = {"repo": "o/r", "tag": "v1.2.3", "commit": "a" * 40, "manifest_sha256": "b" * 64, "kind": "harness",
            "mechanism": "vendor", "paths": ["x"], "exceptions": []}
    up.validate_pin(good)
    for k, v in [("tag", "v1.2"), ("commit", "abc"), ("mechanism", "rsync")]:
        with pytest.raises(up.UpstreamError):
            up.validate_pin(dict(good, **{k: v}))
    with pytest.raises(up.UpstreamError, match="not an upstream-owned path"):
        up.validate_pin(dict(good, exceptions=[{"path": "y", "sha256": "c", "expires": FUTURE, "reason": "r"}]))
    with pytest.raises(up.UpstreamError, match="UTC"):
        up.validate_pin(dict(good, exceptions=[{"path": "x", "sha256": "c", "expires": Y_FAR + "-01-01T00:00:00+02:00",
                                                "reason": "r"}]))


# ---------- Copier repos ----------

def test_copier_round_trip(tmp_path, monkeypatch):
    pytest.importorskip("copier")
    u = tmp_path / "tpl"
    u.mkdir()
    git(u, "init", "-q")
    write(u, "copier.yml", "_subdirectory: t\nname:\n  type: str\n  default: Hub\n")
    write(u, "t/{{ _copier_conf.answers_file }}.jinja", "{{ _copier_answers|to_nice_yaml -}}\n")
    write(u, "t/AGENTS.md.jinja", "talk to {{ name }}\n")
    write(u, "t/rules/a.md", "rule a\n")
    release(u, "v0.1.0", {})
    release(u, "v0.2.0", {"t/rules/a.md": "rule a v2\n", "t/rules/b.md": "rule b\n"})
    c = tmp_path / "product"
    sh(tmp_path, sys.executable, "-m", "copier", "copy", "--vcs-ref", "v0.1.0", "--defaults", "--quiet",
       "-d", "name=Lead", "-a", ".copier-answers.pah.yml", str(u), str(c))
    git(c, "init", "-q")
    install_kit_tools(c)                                            # kit files only: no consumer hook runs
    write(c, "src/app.py", "print('product')\n")
    git(c, "add", "-A"); git(c, "commit", "-qm", "product")
    monkeypatch.setenv("UPSTREAM_URL", str(u))
    r = update(c, "v0.1.0", "--init", "copier")
    assert r.returncode == 0, r.stderr
    assert set(pin(c)["paths"]) == {"AGENTS.md", "rules/a.md"}
    assert drift(c).returncode == 0
    write(c, "AGENTS.md", "talk to someone else\n")
    r = drift(c)
    assert r.returncode == 1 and "AGENTS.md: differs from a fresh render" in r.stdout
    git(c, "checkout", "--", "AGENTS.md")
    # a foreign template source in the answers file is refused before anything changes
    ans = c / ".copier-answers.pah.yml"
    good = ans.read_text()
    ans.write_text(good.replace(str(u), "gh:someone/else"))
    git(c, "commit", "-qam", "foreign source")
    r = update(c, "v0.2.0")
    assert r.returncode == 2 and "is not the pinned upstream" in r.stderr
    git(c, "reset", "-q", "--hard", "HEAD~1")
    # v0.2.0 renders rules/b.md; a private, git-ignored file already sits there: refused, file untouched
    write(c, ".gitignore", "rules/b.md\n")
    git(c, "add", "-A"); git(c, "commit", "-qm", "ignore")
    write(c, "rules/b.md", "private overlay\n")
    before = _state(c)
    r = update(c, "v0.2.0")
    assert r.returncode == 1 and "rules/b.md: a local file differs" in r.stderr
    assert (c / "rules/b.md").read_text() == "private overlay\n" and _state(c) == before
    (c / "rules/b.md").unlink()
    r = update(c, "v0.2.0")
    assert r.returncode == 0, r.stderr
    assert (c / "rules/b.md").read_text() == "rule b\n" and (c / "AGENTS.md").read_text() == "talk to Lead\n"
    assert (c / "src/app.py").exists() and pin(c)["tag"] == "v0.2.0"
    assert "v0.2.0" in (c / ".copier-answers.pah.yml").read_text()
    assert drift(c).returncode == 0
    # a rendered path the product owns: mark it overlay, change it freely, drift stays green
    p = pin(c)
    p["paths"].remove("AGENTS.md")
    p["overlay"] = ["AGENTS.md"]
    (c / ".upstream.json").write_text(json.dumps(p, indent=2) + "\n")
    write(c, "AGENTS.md", "the product's own instructions\n")
    git(c, "commit", "-qam", "AGENTS.md is overlay")
    assert drift(c).returncode == 0


def test_consumer_hook_and_overlay_files_are_not_copied(world):
    # the fixture copies only the kit's tool files, so a consumer's own hook never runs inside these tests
    names = sorted(p.name for p in (world["c"] / "tools" / "upstream").iterdir())
    assert set(names) <= set(KIT_TOOLS) and "post-update" not in names


def test_tools_folder_with_a_post_update_hook_stays_hermetic(world, tmp_path, monkeypatch):
    # a consumer's tools/upstream/ with its own failing post-update hook and an extra file: adoption still passes
    fake = tmp_path / "consumer-tools"
    fake.mkdir()
    for name in KIT_TOOLS:
        if (TOOLS / name).is_file():
            shutil.copy2(TOOLS / name, fake / name)
    (fake / "post-update").write_text("#!/bin/sh\nexit 9\n"); (fake / "post-update").chmod(0o755)
    (fake / "notes.local.md").write_text("mine\n")
    monkeypatch.setattr(sys.modules[__name__], "TOOLS", fake)
    c = tmp_path / "c2"
    c.mkdir()
    git(c, "init", "-q")
    install_kit_tools(c)
    git(c, "add", "-A"); git(c, "commit", "-qm", "tools")
    assert not (c / "tools/upstream/post-update").exists() and not (c / "tools/upstream/notes.local.md").exists()
    r = update(c, "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 0, r.stderr


def test_pinned_files_are_committed_even_when_gitignored(world):
    c = world["c"]
    write(c, ".gitignore", "framework/\n.upstream*.json\n")         # ignores every upstream-owned file and the pin
    git(c, "add", "-A"); git(c, "commit", "-qm", "ignore all of it")
    adopt_v1(world)
    tracked = set(git(c, "ls-files").stdout.split())
    assert set(pin(c)["paths"]) | {".upstream.json", ".upstream-manifest.json"} <= tracked
    assert git(c, "status", "--porcelain").stdout == ""
    assert drift(c).returncode == 0
    r = update(c, "v0.2.0")                                        # an upgrade stages the new file (c.md) too
    assert r.returncode == 0, r.stderr
    tracked = set(git(c, "ls-files").stdout.split())
    assert "framework/c.md" in tracked and set(pin(c)["paths"]) <= tracked


def test_update_fails_closed_when_a_pinned_file_cannot_be_staged(world):
    c = world["c"]
    hook = c / "tools/upstream/post-update"                       # the hook removes a pinned file after the writes
    hook.write_text("#!/bin/sh\nrm framework/tools/a.py\n"); hook.chmod(0o755)
    git(c, "add", "-A"); git(c, "commit", "-qm", "hook")
    before = _state(c)
    r = update(c, "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 1 and "pinned file missing" in r.stderr and _state(c) == before
    assert not (c / ".upstream.json").exists()


def test_stage_pinned_unit(tmp_path):
    git(tmp_path, "init", "-q")
    write(tmp_path, ".gitignore", "ign/\n")
    write(tmp_path, "ign/a[1].txt", "x\n")                          # ignored, and a glob character in the name
    write(tmp_path, "ign/a1.txt", "y\n")
    upd.stage_pinned(str(tmp_path), {"ign/a[1].txt": b"x\n"})
    assert git(tmp_path, "ls-files").stdout.split() == ["ign/a[1].txt"]   # literal path: a1.txt is not staged
    with pytest.raises(up.UpstreamError, match="missing"):
        upd.stage_pinned(str(tmp_path), {"ign/missing.txt": b""})
    with pytest.raises(up.UpstreamError, match="verified bytes"):  # bytes on disk are not the expected ones
        upd.stage_pinned(str(tmp_path), {"ign/a1.txt": b"other\n"})
    with pytest.raises(TypeError):
        upd.stage_pinned(str(tmp_path), ["ign/a1.txt"])


def test_stage_pinned_refuses_links_and_other_files(tmp_path):
    git(tmp_path, "init", "-q")
    write(tmp_path, "real.txt", "x\n")
    os.symlink("real.txt", tmp_path / "link.txt")                  # same bytes when followed: still refused
    with pytest.raises(up.UpstreamError, match="symbolic link"):
        upd.stage_pinned(str(tmp_path), {"link.txt": b"x\n"})
    (tmp_path / "d").mkdir()
    write(tmp_path, "d/f.txt", "x\n")
    os.symlink("d", tmp_path / "dl")                                # a link on the path
    with pytest.raises(up.UpstreamError, match="symbolic link"):
        upd.stage_pinned(str(tmp_path), {"dl/f.txt": b"x\n"})
    os.mkfifo(tmp_path / "fifo")                                   # refused without blocking on the FIFO
    with pytest.raises(up.UpstreamError, match="not a regular file"):
        upd.stage_pinned(str(tmp_path), {"fifo": b""})
    with pytest.raises(up.UpstreamError, match="directory"):
        upd.stage_pinned(str(tmp_path), {"d": b""})
    assert git(tmp_path, "ls-files").stdout == ""                  # nothing was staged


def test_stage_pinned_verifies_index_mode_and_blob(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    write(tmp_path, "f.txt", "x\n")
    real_run = up.run

    def add_then_swap_to_link(cmd, *a, **k):                       # the index ends up with a symlink entry
        r = real_run(cmd, *a, **k)
        if "add" in cmd:
            blob = real_run(["git", "-C", str(tmp_path), "hash-object", "-w", "--stdin"], input=b"x\n").stdout.decode().strip()
            real_run(["git", "-C", str(tmp_path), "update-index", "--cacheinfo", f"120000,{blob},f.txt"])
        return r
    monkeypatch.setattr(up, "run", add_then_swap_to_link)
    with pytest.raises(up.UpstreamError, match="mode 120000"):
        upd.stage_pinned(str(tmp_path), {"f.txt": b"x\n"})
    monkeypatch.setattr(up, "run", real_run)
    git(tmp_path, "rm", "-q", "-f", "--cached", "f.txt")
    write(tmp_path, ".gitattributes", "*.txt filter=shout\n")      # a clean filter changes what git stores
    git(tmp_path, "config", "filter.shout.clean", "tr a-z A-Z")
    with pytest.raises(up.UpstreamError, match="staged blob is not the verified bytes"):
        upd.stage_pinned(str(tmp_path), {"f.txt": b"x\n"})


def test_post_update_hook_swapping_a_pinned_file_for_a_link_is_refused(world, tmp_path):
    c = world["c"]
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.py").write_text("A = 1\n")                        # identical bytes behind the link
    hook = c / "tools/upstream/post-update"
    hook.write_text(f"#!/bin/sh\nrm framework/tools/a.py\nln -s {outside / 'a.py'} framework/tools/a.py\n")
    hook.chmod(0o755)
    git(c, "add", "-A"); git(c, "commit", "-qm", "hook")
    before = _state(c)
    r = update(c, "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 1 and "symbolic link" in r.stderr and _state(c) == before
    assert not (c / ".upstream.json").exists() and (outside / "a.py").read_text() == "A = 1\n"
    for target in (".upstream.json", ".upstream-manifest.json"):  # the pin and its manifest copy too
        hook.write_text(f"#!/bin/sh\ncp {target} {outside}/copy\nrm {target}\nln -s {outside}/copy {target}\n")
        git(c, "commit", "-qam", "hook " + target)
        before = _state(c)
        r = update(c, "v0.1.0", "--init", "personal-memory")
        assert r.returncode == 1 and "symbolic link" in r.stderr and _state(c) == before, (target, r.stderr)


def test_post_update_hook_editing_a_pinned_file_is_refused(world):
    c = world["c"]
    hook = c / "tools/upstream/post-update"
    hook.write_text("#!/bin/sh\necho '# edited' >> framework/tools/a.py\n"); hook.chmod(0o755)
    git(c, "add", "-A"); git(c, "commit", "-qm", "hook")
    before = _state(c)
    r = update(c, "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 1 and "verified bytes" in r.stderr and _state(c) == before


def test_post_update_hook_that_is_a_link_is_refused(world, tmp_path):
    c = world["c"]
    real = tmp_path / "hook.sh"
    real.write_text("#!/bin/sh\nexit 0\n"); real.chmod(0o755)
    os.symlink(real, c / "tools/upstream/post-update")
    git(c, "add", "-A"); git(c, "commit", "-qm", "linked hook")
    before = _state(c)
    r = update(c, "v0.1.0", "--init", "personal-memory")
    assert r.returncode == 1 and "post-update" in r.stderr and "not a regular file" in r.stderr
    assert _state(c) == before


def test_hook_runs_from_the_checked_descriptor_not_the_path(world, tmp_path):
    """The hook is opened (no link followed) and checked once; swapping the path afterwards for a link to another
    script does not change what runs."""
    c = world["c"]
    hook = c / "tools/upstream/post-update"
    hook.write_text("#!/bin/sh\necho checked > ran.txt\n"); hook.chmod(0o755)
    evil = tmp_path / "evil.sh"
    evil.write_text("#!/bin/sh\necho swapped > ran.txt\n"); evil.chmod(0o755)
    hfd = upd.open_hook(str(c))
    assert hfd is not None
    os.rename(hook, tmp_path / "old-hook")                         # the path now names a link to another script
    os.symlink(evil, hook)
    assert upd.run_hook(hfd, str(c), dict(os.environ)) == 0
    assert (c / "ran.txt").read_text() == "checked\n"
    with pytest.raises(up.UpstreamError, match="not a regular file"):
        upd.open_hook(str(c))


def test_folder_cleanup_never_follows_a_replaced_parent(world, tmp_path):
    """Empty-folder cleanup (after a removal, and on rollback) inspects and removes folders only through no-follow
    descriptors: a parent swapped for a link to an outside tree never gets an outside folder removed."""
    c = world["c"]
    outside = tmp_path / "outside"
    (outside / "b").mkdir(parents=True)                            # empty, and named like the repo's folder
    write(c, "a/b/f.txt", "x\n")
    txn = upd.Txn(str(c))
    txn._remember("a/b/f.txt")
    os.rename(c / "a", tmp_path / "old-a")                         # a/ is now a link to outside/
    os.symlink(outside, c / "a")
    with pytest.raises((OSError, up.UpstreamError)):                # the removal itself refuses the link
        txn.remove("a/b/f.txt")
    assert not up.rmdir_if_empty(str(c), "a/b") and (outside / "b").is_dir()
    os.unlink(c / "a")
    txn = upd.Txn(str(c))
    txn.write("n1/n2/f.txt", b"x\n")                                # creates n1/ and n1/n2/
    assert txn.dirs == ["n1", "n1/n2"]
    os.rename(c / "n1", tmp_path / "old-n1")
    (outside / "n2").mkdir()
    os.symlink(outside, c / "n1")
    txn.rollback()
    assert (outside / "n2").is_dir() and (outside / "b").is_dir()   # nothing outside was removed
    assert up.lexists_nofollow(str(c), "n1") and not up.lexists_nofollow(str(c), "n1/n2")


def test_pinned_file_replaced_by_a_link_is_refused_by_update_and_drift(world, tmp_path):
    c = world["c"]
    adopt_v1(world)
    outside = tmp_path / "outside"
    outside.mkdir()
    shutil.copy2(c / "framework/b.md", outside / "b.md")             # same bytes: following the link would pass
    (c / "framework/b.md").unlink()
    os.symlink(outside / "b.md", c / "framework/b.md")
    r = drift(c)
    assert r.returncode == 1 and "framework/b.md: is a symbolic link" in r.stdout
    git(c, "add", "-A"); git(c, "commit", "-qm", "link")
    before = _state(c)
    release(world["up"], "v0.2.1", {"personal-memory/framework/b.md": "old doc\n"})
    r = update(c, "v0.2.1")
    assert r.returncode == 2 and "symbolic link" in r.stderr and _state(c) == before
    assert (outside / "b.md").read_text() == "old doc\n"


def test_drift_refuses_linked_pin_and_manifest_copy(world, tmp_path):
    c = world["c"]
    adopt_v1(world)
    outside = tmp_path / "outside"
    outside.mkdir()
    for name in (".upstream-manifest.json", ".upstream.json"):
        shutil.copy2(c / name, outside / name)
        (c / name).unlink()
        os.symlink(outside / name, c / name)
        r = drift(c)
        assert r.returncode == 1 and f"{name}: is a symbolic link" in r.stdout, (name, r.stdout)
        (c / name).unlink()
        git(c, "checkout", "--", name)
    assert drift(c).returncode == 0


def test_read_regular_never_follows_or_blocks(tmp_path):
    write(tmp_path, "d/f.txt", "x\n")
    assert up.read_regular(str(tmp_path), "d/f.txt")[0] == b"x\n"
    assert up.read_regular(str(tmp_path), "d/none.txt", missing_ok=True) is None
    assert up.read_regular(str(tmp_path), "nodir/none.txt", missing_ok=True) is None
    with pytest.raises(up.UpstreamError, match="missing"):
        up.read_regular(str(tmp_path), "d/none.txt")
    os.symlink("d", tmp_path / "dl")
    os.symlink("f.txt", tmp_path / "d" / "fl")
    os.mkfifo(tmp_path / "d" / "fifo")
    for rel, msg in (("dl/f.txt", "symbolic link"), ("d/fl", "symbolic link"), ("d/fifo", "not a regular file"),
                     ("d", "directory"), ("d/f.txt/x", "not a directory")):
        with pytest.raises(up.UpstreamError, match=msg):
            up.read_regular(str(tmp_path), rel)
    os.symlink(tmp_path / "d" / "f.txt", tmp_path / "pin-link")
    with pytest.raises(up.UpstreamError, match="symbolic link"):
        up.sha256_file(tmp_path / "pin-link")


def test_sha256_file_never_follows_a_linked_folder(tmp_path):
    write(tmp_path, "real/f.txt", "x\n")
    want = up.sha256_bytes(b"x\n")
    assert up.sha256_file("real/f.txt", root=tmp_path) == want
    os.symlink(tmp_path / "real", tmp_path / "dl")                   # a linked folder on the path, same bytes behind it
    for call in (lambda: up.sha256_file("dl/f.txt", root=tmp_path), lambda: up.sha256_file(tmp_path / "dl" / "f.txt")):
        with pytest.raises(up.UpstreamError, match="symbolic link"):
            call()


def test_lexists_strict_refuses_a_linked_folder(tmp_path):
    write(tmp_path, "real/f.txt", "x\n")
    write(tmp_path, "plain", "x\n")
    os.symlink(tmp_path / "real", tmp_path / "dl")
    assert up.lexists_nofollow(str(tmp_path), "real/f.txt", strict=True)
    assert not up.lexists_nofollow(str(tmp_path), "none/f.txt", strict=True)    # a missing folder is just absent
    assert not up.lexists_nofollow(str(tmp_path), "dl/f.txt")                    # lenient: not there
    for rel in ("dl/f.txt", "plain/f.txt"):
        with pytest.raises(up.UpstreamError, match="symbolic link or not a directory"):
            up.lexists_nofollow(str(tmp_path), rel, strict=True)


def test_removal_under_a_linked_folder_stops_the_update(world, tmp_path, monkeypatch):
    c = world["c"]
    adopt_v1(world)                                                   # pins framework/b.md, which v0.2.0 drops
    outside = tmp_path / "outside"
    shutil.copytree(c / "framework", outside)
    shutil.rmtree(c / "framework")
    os.symlink(outside, c / "framework")
    git(c, "add", "-A"); git(c, "commit", "-qm", "link")
    before = _state(c)
    r = update(c, "v0.2.0")
    assert r.returncode == 2 and "symbolic link" in r.stderr and _state(c) == before
    assert (outside / "b.md").read_text() == "old doc\n"
    # the removal check itself refuses, even if the up-front path check were raced past
    monkeypatch.setattr(up, "safe_path", lambda repo, rel: None)
    with pytest.raises(up.UpstreamError, match="symbolic link or not a directory"):
        upd.plan(str(c), pin(c), {}, "v0.2.0", False, lambda s: None)


def test_journal_and_pin_writer_refuse_non_regular_files(world, tmp_path):
    c = world["c"]
    os.mkfifo(c / "fifo")
    with pytest.raises(up.UpstreamError, match="not a regular file"):   # never opened for blocking I/O
        upd.Txn(str(c)).write("fifo", b"x")
    outside = tmp_path / "outside.json"
    outside.write_text("keep\n")
    os.symlink(outside, c / ".upstream.json")
    good = {"repo": "o/r", "tag": "v1.2.3", "commit": "a" * 40, "manifest_sha256": "b" * 64, "kind": "harness",
            "mechanism": "vendor", "paths": ["x"], "exceptions": []}
    with pytest.raises(OSError):                                    # O_NOFOLLOW: not written through the link
        up.write_pin(str(c), good)
    with pytest.raises(up.UpstreamError, match="symbolic link"):
        up.load_pin(str(c))
    assert outside.read_text() == "keep\n"
    hard = tmp_path / "hard.txt"                                   # a hard link to an outside file: replaced,
    hard.write_text("outside\n")                                   # never written through
    os.link(hard, c / "h.txt")
    txn = upd.Txn(str(c))
    txn.write("h.txt", b"new\n")
    assert hard.read_text() == "outside\n" and (c / "h.txt").read_text() == "new\n"
    txn.rollback()
    assert hard.read_text() == "outside\n" and (c / "h.txt").read_text() == "outside\n"


def test_copier_answers_file_that_is_a_link_is_refused(tmp_path, monkeypatch):
    pytest.importorskip("copier")
    u = tmp_path / "tpl"
    u.mkdir()
    git(u, "init", "-q")
    write(u, "copier.yml", "_subdirectory: t\nname:\n  type: str\n  default: Hub\n")
    write(u, "t/{{ _copier_conf.answers_file }}.jinja", "{{ _copier_answers|to_nice_yaml -}}\n")
    write(u, "t/AGENTS.md.jinja", "talk to {{ name }}\n")
    release(u, "v0.1.0", {})
    c = tmp_path / "product"
    sh(tmp_path, sys.executable, "-m", "copier", "copy", "--vcs-ref", "v0.1.0", "--defaults", "--quiet",
       "-a", ".copier-answers.pah.yml", str(u), str(c))
    git(c, "init", "-q")
    install_kit_tools(c)
    outside = tmp_path / "answers.yml"
    shutil.move(c / ".copier-answers.pah.yml", outside)
    os.symlink(outside, c / ".copier-answers.pah.yml")
    git(c, "add", "-A"); git(c, "commit", "-qm", "product")
    monkeypatch.setenv("UPSTREAM_URL", str(u))
    before = _state(c)
    r = update(c, "v0.1.0", "--init", "copier")
    assert r.returncode == 2 and "symbolic link" in r.stderr and _state(c) == before


def test_workflow_templates_are_secret_safe():
    if not (TOOLS / "workflows" / "upstream-upgrade.yml").is_file():
        pytest.skip("no workflows/ folder in this copy of tools/upstream")
    wf = (TOOLS / "workflows" / "upstream-upgrade.yml").read_text()
    assert "workflow_dispatch" in wf and "cron:" in wf
    jobs = wf.split("\n  open-pr:")[0]
    assert "secrets." not in jobs, "the update job must run without secrets"
    assert "ARCH_REFRESH_APP_PRIVATE_KEY" in wf and "actions/create-github-app-token" in wf
    assert "needs-conflict-resolution" in wf and "--draft" in wf


def test_workflow_jobs_read_contents_and_pin_actions_by_sha():
    import re
    if not (TOOLS / "workflows" / "upstream-upgrade.yml").is_file():
        pytest.skip("no workflows/ folder in this copy of tools/upstream")
    wf = (TOOLS / "workflows" / "upstream-upgrade.yml").read_text()
    jobs = re.split(r"\n  ([a-z-]+):\n", "\n" + wf.split("\njobs:\n", 1)[1])
    names, bodies = jobs[1::2], jobs[2::2]
    assert names == ["check", "update", "open-pr"]
    for name, body in zip(names, bodies):
        assert re.search(r"\n    permissions:\n      contents: read\b", "\n" + body), f"{name}: needs contents: read"
        assert "permissions: {}" not in body and "write" not in body.split("steps:")[0], name
    uses = re.findall(r"uses:\s*(\S+)", wf)
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in uses), uses
