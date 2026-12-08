#!/usr/bin/env python3
"""shard-run: run one share of a test list, retry a failed test once, flag flaky tests (stdlib only).

  python3 shard_run.py [--shard N] [--of M] [--list] LIST_FILE

LIST_FILE holds one test command per line (run with `bash -c`); blank lines and lines starting with `#` are
ignored. The tests are dealt out in turn: share N of M gets every M-th test starting at test N. --shard and --of
default to $E2E_SHARD and $E2E_SHARDS (set by the reusable workflow), else 1 of 1. --list prints the share
without running it.

Every test in the share runs, even after one fails, so one run reports every failure. A test that fails is run
once more: passing then counts as a pass but is flagged (a ::warning:: line in GitHub Actions) so a flaky test
is seen, not hidden. Exit 0 when every test passed, 1 when any failed twice, 2 on a usage error.
"""
import argparse, os, subprocess, sys, time


def read_list(text):
    """The test commands in a list file, in order. Duplicates are an error: each test runs in exactly one share."""
    tests = [line.strip() for line in text.splitlines()]
    tests = [t for t in tests if t and not t.startswith("#")]
    seen = set()
    for t in tests:
        if t in seen:
            raise ValueError("duplicate test in the list: %s" % t)
        seen.add(t)
    return tests


def share_of(tests, shard, of):
    """Share `shard` (1-based) of `of`: every `of`-th test, starting at the shard's own place."""
    if isinstance(shard, bool) or isinstance(of, bool) or not isinstance(shard, int) or not isinstance(of, int) \
            or of < 1 or shard < 1 or shard > of:
        raise ValueError("bad shard %r of %r" % (shard, of))
    return [t for i, t in enumerate(tests) if i % of == shard - 1]


def run_share(tests, runner, out=print, ci=False, clock=time.monotonic):
    """Run each test with `runner(cmd) -> bool`, retrying a failure once. Returns (failed, flaky)."""
    failed, flaky = [], []
    for t in tests:
        started = clock()
        if ci:
            out("::group::%s" % t)
        ok = runner(t)
        if not ok:
            out("%s failed; running it once more" % t)
            ok = runner(t)
            if ok:
                flaky.append(t)
        if ci:
            out("::endgroup::")
        out("%s %s (%d s)" % ("PASS" if ok else "FAIL", t, round(clock() - started)))
        if not ok:
            failed.append(t)
    for t in flaky:
        out("%s%s failed once and passed when run again (flaky)" % ("::warning::" if ci else "warning: ", t))
    for t in failed:
        out("%s%s failed twice. Reproduce it alone, locally, before pushing a fix" % ("::error::" if ci else "error: ", t))
    return failed, flaky


def _int_env(name, default):
    v = os.environ.get(name, "")
    try:
        return int(v) if v else default
    except ValueError:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="shard_run", description="Run one share of a test list.")
    ap.add_argument("--shard", type=int, default=_int_env("E2E_SHARD", 1))
    ap.add_argument("--of", type=int, default=_int_env("E2E_SHARDS", 1))
    ap.add_argument("--list", action="store_true", help="print the share without running it")
    ap.add_argument("list_file")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        with open(a.list_file, encoding="utf-8") as f:
            tests = read_list(f.read())
        mine = share_of(tests, a.shard, a.of)
    except (OSError, ValueError) as e:
        print("shard_run: %s" % e, file=sys.stderr)
        return 2
    if a.list:
        for t in mine:
            print(t)
        return 0
    ci = bool(os.environ.get("GITHUB_ACTIONS"))

    def runner(cmd):
        sys.stdout.flush()
        return subprocess.run(["bash", "-c", cmd]).returncode == 0

    failed, _ = run_share(mine, runner, out=lambda s: print(s, flush=True), ci=ci)
    if failed:
        return 1
    print("OK: share %d of %d, %d tests" % (a.shard, a.of, len(mine)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
