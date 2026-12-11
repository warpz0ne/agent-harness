#!/usr/bin/env python3
"""Kit check: fail hard when a required kit submodule is missing, so an agent never runs without its rules (stdlib only).

  python3 .kit/harness/scripts/kit_check.py [--root DIR] [--paths PATH ...]

Without <root>/agents.yml (legacy behaviour), each path (relative to --root, default the current directory) must be
a non-empty file. Defaults:
  .kit/harness/AGENTS.base.md
  .kit/template/standards/INDEX.md

With <root>/agents.yml the checks follow the project's choices:
  .kit/harness/AGENTS.base.md             when harness.use_ours is true
  .kit/template/standards/INDEX.md        when template.use_ours is true
  .kit/memory/framework/AGENTS-BASE.md    when memory.use_our_kit is true
The contract major in each present kit's contracts.json must equal the major the project declares; a newer
minor than contract_minor_seen prints a GitHub warning. When .copier-answers.yml records the same choices, they
must agree with agents.yml. Prints the version each kit is on (git describe) and which rules are on, never the
memory store name. Exit 1 with a plain message on any problem, 0 otherwise.
"""
import argparse, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "agents-config"))
import agents_config  # noqa: E402

DEFAULT_PATHS = [".kit/harness/AGENTS.base.md", ".kit/template/standards/INDEX.md"]
HARNESS_FILE, TEMPLATE_FILE, MEMORY_FILE = DEFAULT_PATHS[0], DEFAULT_PATHS[1], ".kit/memory/framework/AGENTS-BASE.md"
VERSION_RE = re.compile(r"(\d+)\.(\d+)")
# .copier-answers.yml key -> (section, agents.yml key)
COPIER_KEYS = {"use_our_harness": ("harness", "use_ours"), "use_our_memory_kit": ("memory", "use_our_kit"),
               "harness_memory_rules": ("harness", "memory_rules")}


def kit_dir(rel):
    """The submodule folder for a checked path: the first two components when under .kit/, else its folder."""
    parts = rel.replace("\\", "/").split("/")
    return "/".join(parts[:2]) if len(parts) > 2 and parts[0] == ".kit" else os.path.dirname(rel)


def version(root, rel):
    """The kit's `git describe --tags --always` output for a checked path, or None when git cannot tell."""
    d = os.path.join(root, kit_dir(rel))
    try:
        r = subprocess.run(["git", "-C", d, "describe", "--tags", "--always"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None if r.returncode == 0 else None


def check(root, paths):
    """Return (problems, report lines) for a list of required files."""
    problems, report = [], []
    for rel in paths:
        p = os.path.join(root, rel)
        if not os.path.isfile(p):
            problems.append(f"missing: {rel}")
        elif os.path.getsize(p) == 0:
            problems.append(f"empty: {rel}")
        else:
            report.append(f"ok: {rel} (version {version(root, rel) or 'unknown'})")
    return problems, report


def contract_check(root, kit, key, section_cfg, label):
    """Compare a kit's contracts.json with the major the project declares. Returns (problems, warnings)."""
    rel = f".kit/{kit}/contracts.json"
    try:
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            provided = json.load(f)[key]
        m = VERSION_RE.fullmatch(provided)
        if not m:
            raise ValueError
    except OSError:
        return [f"missing: {rel}"], []
    except (ValueError, KeyError, TypeError):
        return [f"invalid: {rel} (expected a {key} version like 1.0)"], []
    major, minor = int(m.group(1)), int(m.group(2))
    declared = section_cfg["contract"]
    if major != declared:
        return [f"contract mismatch: {label} provides major {major} but this project supports major {declared}"], []
    seen = section_cfg.get("contract_minor_seen")
    if seen is not None and minor > seen:
        return [], [f"::warning::{label} contract {major}.{minor} is newer than contract_minor_seen {seen}; "
                    f"read the release notes for the Contract change line and update contract_minor_seen"]
    return [], []


def copier_check(root, cfg):
    """Compare the choices recorded in .copier-answers.yml (when present) with agents.yml. Returns a list of problems."""
    p = os.path.join(root, ".copier-answers.yml")
    if not os.path.isfile(p):
        return []
    try:
        text = agents_config.read_text(p)
    except agents_config.ConfigError as e:
        return [f"invalid: .copier-answers.yml ({e})"]
    found = agents_config.flat_values(text, COPIER_KEYS)
    bad = [k for k, v in found.items() if isinstance(v, bool) and v != cfg[COPIER_KEYS[k][0]][COPIER_KEYS[k][1]]]
    return [f"disagrees with agents.yml: .copier-answers.yml {k}; run `copier update` to re-render agents.yml" for k in bad]


def check_choices(root, cfg, paths=None):
    """Choice-aware checks driven by agents.yml. Returns (problems, report lines)."""
    h, t, m = cfg["harness"], cfg["template"], cfg["memory"]
    required = list(paths) if paths else (
        ([HARNESS_FILE] if h["use_ours"] else []) + ([TEMPLATE_FILE] if t["use_ours"] else []) +
        ([MEMORY_FILE] if m["use_our_kit"] else []))
    problems, report = check(root, required)
    warnings = []
    for use, kit, key, sec, label in ((h["use_ours"], "harness", "harness_rules", h, "harness_rules"),
                                      (m["use_our_kit"], "memory", "memory_store", m, "memory_store")):
        if use and not any(p.startswith(f"missing: .kit/{kit}/") for p in problems):
            pr, wr = contract_check(root, kit, key, sec, label)
            problems += pr
            warnings += wr
    problems += copier_check(root, cfg)
    on = agents_config.effective(cfg)["memory_rules"]
    kits = [n for n, u in (("harness", h["use_ours"]), ("template", t["use_ours"]), ("memory", m["use_our_kit"])) if u]
    report.append("rules: memory rules " + ("on" if on else "off") + "; kits present: " + (", ".join(kits) or "none"))
    return problems, report + warnings


def main(argv=None):
    """Command-line entry point. Prints the report to stdout and problems to stderr; returns 1 on any problem, else 0."""
    ap = argparse.ArgumentParser(description="Fail if a required kit submodule is missing or empty.")
    ap.add_argument("--root", default=os.getcwd())
    ap.add_argument("--paths", nargs="+", default=None)
    a = ap.parse_args(argv)
    try:
        cfg = agents_config.load(a.root)
    except agents_config.ConfigError as e:
        print(f"invalid: agents.yml ({e})", file=sys.stderr)
        print("kit_check: FAILED. Fix agents.yml (see tools/agents-config).", file=sys.stderr)
        return 1
    if cfg is None:
        problems, report = check(a.root, a.paths or DEFAULT_PATHS)
    else:
        problems, report = check_choices(a.root, cfg, a.paths)
    for line in report:
        print(line)
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print("kit_check: FAILED. Run `git submodule update --init --recursive` and try again. "
              "Agents must not run without the kit rules.", file=sys.stderr)
        return 1
    print("kit_check: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
