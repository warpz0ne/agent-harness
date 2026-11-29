"""Runs the arch-doc tool's own unit tests (tools/arch-doc/tests) inside the root suite, so CI covers them."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_arch_doc_unit_tests_pass():
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tools/arch-doc/tests"), top_level_dir=str(ROOT / "tools/arch-doc/tests"))
    result = unittest.TextTestRunner(verbosity=0).run(suite)
    assert result.wasSuccessful(), f"{len(result.failures)} failures, {len(result.errors)} errors"
