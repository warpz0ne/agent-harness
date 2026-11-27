import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "template" / "tools" / "deploy"
DELIVERY = ROOT / "template" / "rules" / "delivery.md"

# The guard, its README and its tests are pinned.
# A change to any of these files needs a reviewed PR that updates the pins here.
PINNED_SHA256 = {
    "guarded-deploy.sh": "31870ea3383ea2d68f45ec8e1f6bdd392883d346590a2cab274090f8ac47eab2",
    "guarded_deploy.py": "7fbb574fc2f44ebddb8b22cea0f92ed77934d18bb2a69f7036ae57a0b5f8ec46",
    "tests/test_guarded_deploy.py": "8bfc29c4b5b1059e0f8c302864543f162b34ce2d17aa0627894e8b0764eae090",
    "README.md": "8d4c97c0ca6a256eb91a00c5f36dee45189b00769d986bd5eadaafe606d9ff8b",
    "tests/test_real_wrangler.py": "491a18a32b98c98808ca7d651833545477011f8db5e38e7f820e25009b7978ff",
}


def test_files_present_and_pinned():
    sh = TOOL / "guarded-deploy.sh"
    assert os.access(sh, os.X_OK)
    assert sh.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash\n")
    for name, digest in PINNED_SHA256.items():
        got = hashlib.sha256((TOOL / name).read_bytes()).hexdigest()
        assert got == digest, name


def test_delivery_rule():
    text = " ".join(DELIVERY.read_text(encoding="utf-8").split())
    for needle in ("guarded-deploy.sh", "ci-ok", "--emergency-rollback", "refused (exit 83)",
                   "`npx wrangler d1 migrations apply <database_name> --remote` (also without `npx`, or with"
                   " `npx --yes`)", "refused (exit 89)",
                   "Agents may use `--yes-noninteractive` only with the owner's explicit OK for that specific"
                   " migration; the prompted path is the default."):
        assert needle in text, needle


def test_no_args_is_usage_error():
    for cmd in ([sys.executable, "-B", str(TOOL / "guarded_deploy.py")], ["bash", str(TOOL / "guarded-deploy.sh")]):
        assert subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=60).returncode == 64, cmd
