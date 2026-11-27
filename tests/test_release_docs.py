"""Release-facing docs stay in step with the release (stdlib + pytest)."""
import pathlib, re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def latest_version():
    m = re.search(r"^## (v\d+\.\d+\.\d+)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    assert m, "CHANGELOG.md has no release entry"
    return m.group(1)


def test_copier_commands_pin_the_latest_release():
    v = latest_version()
    for rel in ("README.md", "personal-memory/README.md", "copier.yml"):
        refs = re.findall(r"--vcs-ref (v\d+\.\d+\.\d+)", (ROOT / rel).read_text(encoding="utf-8"))
        assert refs and set(refs) == {v}, (rel, refs)


def test_framework_readme_says_the_export_scan_is_a_net():
    s = re.sub(r"\s+", " ", (ROOT / "personal-memory/framework/README.md").read_text(encoding="utf-8"))
    assert "the scan is a net, not a proof" in s
    assert "a person (or an independent reviewer) still reads the export" in s
