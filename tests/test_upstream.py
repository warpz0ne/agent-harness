"""Kit-only checks for tools/upstream. The behaviour tests ship with the project-template kind at
project-template/template/tools/upstream/tests/test_upstream.py (consumers run them on their own copy); they run
here against this repo's tools/upstream too."""
import pathlib, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools" / "upstream"
SHIPPED = ROOT / "project-template" / "template" / "tools" / "upstream" / "tests" / "test_upstream.py"


def test_manifest_of_this_repo_is_current():
    assert subprocess.run([sys.executable, str(TOOLS / "manifest.py"), "--check"], capture_output=True).returncode == 0


def test_reusable_drift_workflow_is_secret_safe():
    reusable = (ROOT / ".github" / "workflows" / "upstream-drift.yml").read_text()
    assert "workflow_call" in reusable and "secrets." not in reusable


def test_shipped_tests_pass_against_this_repos_tools(tmp_path):
    r = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", str(SHIPPED)],
                       cwd=tmp_path, capture_output=True, text=True, timeout=600,
                       env={**__import__("os").environ, "UPSTREAM_TOOLS": str(TOOLS)})
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
    assert " passed" in r.stdout and "failed" not in r.stdout


def test_shipped_tests_are_carried_by_the_project_template_kind():
    sys.path.insert(0, str(TOOLS))
    import upstream as up
    files = up.build_manifest(str(ROOT))["kinds"]["project-template"]["files"]
    assert "template/tools/upstream/tests/test_upstream.py" in files
    assert not [p for p in files if p.startswith("template/tools/upstream/") and not p.startswith("template/tools/upstream/tests/")]
