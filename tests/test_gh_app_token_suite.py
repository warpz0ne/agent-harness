"""Runs the gh-app-token tool's own unit tests (tools/gh-app-token/tests) inside the root suite, so CI covers them."""
import unittest

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_gh_app_token_unit_tests_pass():
    pytest.importorskip("cryptography", reason="the helper's tests generate RSA keys with cryptography (not installed in CI)")
    d = str(ROOT / "tools/gh-app-token/tests")
    suite = unittest.defaultTestLoader.discover(d, top_level_dir=d)
    result = unittest.TextTestRunner(verbosity=0).run(suite)
    assert result.wasSuccessful(), f"{len(result.failures)} failures, {len(result.errors)} errors"
