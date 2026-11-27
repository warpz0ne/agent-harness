"""The root copier.yml stays in step with project-template/copier.yml."""
import pathlib, re
ROOT = pathlib.Path(__file__).resolve().parent.parent

def keys(p):
    return {m.group(1) for m in re.finditer(r"(?m)^([a-z_][a-z0-9_]*):", (ROOT / p).read_text()) if not m.group(1).startswith("_")}

def test_root_asks_every_project_template_question():
    assert keys("project-template/copier.yml") <= keys("copier.yml")

def test_root_routes_both_kinds():
    s = (ROOT / "copier.yml").read_text()
    assert "project-template/template" in s and "personal-memory" in s
    assert (ROOT / "project-template/template").is_dir() and (ROOT / "personal-memory/framework").is_dir()
