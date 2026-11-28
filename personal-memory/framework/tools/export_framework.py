"""Export the framework alone into an empty directory, test it there, and scan it for private tokens (stdlib only).

  python3 framework/tools/export_framework.py <empty-target-dir> [--with-templates] [--allow-no-data]

Before anything is copied (exit 2 and the target is left untouched):
  - the source repository must have a data layer configured, since without one the token scan has nothing to look
    for; --allow-no-data exports anyway (a standalone framework checkout, or an intentional token-free run);
  - the files to copy are those git tracks under the framework directory (git ls-files); git must be available and
    none of them may be a symbolic link (or sit under one), so nothing outside the framework can be pulled in.

Steps, each of which must pass (exit 0) or the export is reported as failed (exit 1, with file:line for every hit):
  1. copy the tracked framework files, and nothing else, into the target as a standalone checkout (their paths
     relative to the framework directory; untracked files, the data directory, root files, version-control
     metadata and __pycache__ stay behind; a tracked file is copied as it is in the working tree);
  2. write a minimal memory.config.json there pointing at an empty data directory, or with --with-templates at the
     framework's own template data set (templates/data);
  3. scan every copied file, name and line for the source repository's private tokens (tools/privacy_tokens.py:
     names, full dates, amounts) and, outside tests/, for graphlib.scan_forbidden shapes; a file that is not UTF-8
     text cannot be scanned and counts as a hit;
  4. run the copied framework's own test suite in a subprocess (python3 -m unittest discover -s tests, from the target).

With --allow-no-data and no data layer the token scan has nothing to look for and says so; the other steps run.
What is NOT exported: version-control history. Publish a fresh repository from the target directory.
"""
import json, os, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config
import tools.privacy_tokens as pt

class ExportError(Exception):
    """A precondition failed; nothing has been copied."""

def tracked_files(src=None):
    """Paths (relative to src, forward slashes) of the files git tracks under src. Raises ExportError when git is
    unavailable, src is not in a git work tree, a tracked path is a symbolic link or lies under one, or is missing."""
    src = os.path.abspath(src or config.FRAMEWORK_DIR)
    try:
        r = subprocess.run(["git", "ls-files", "-z", "--", "."], cwd=src, capture_output=True)
    except OSError as e:
        raise ExportError(f"git is needed to list the tracked framework files: {e}")
    if r.returncode: raise ExportError("git ls-files failed in " + src + ": " + r.stderr.decode(errors="replace").strip())
    rels = sorted(x for x in r.stdout.decode("utf-8").split("\0") if x)
    if not rels: raise ExportError(f"git tracks no files under {src}")
    bad, missing = [], []
    for rel in rels:
        parts = rel.split("/")
        for i in range(1, len(parts) + 1):
            if os.path.islink(os.path.join(src, *parts[:i])): bad.append("/".join(parts[:i])); break
        else:
            if not os.path.isfile(os.path.join(src, *parts)): missing.append(rel)
    if bad: raise ExportError("refusing to export symbolic links: " + ", ".join(sorted(set(bad))))
    if missing: raise ExportError("tracked but missing from the working tree: " + ", ".join(missing))
    return rels

def copy_framework(target, rels, src=None):
    src = src or config.FRAMEWORK_DIR
    for rel in rels:
        dst = os.path.join(target, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(src, *rel.split("/")), dst)

def write_config(target, with_templates):
    cfg = {"_comment": "Standalone framework checkout written by tools/export_framework.py. Point data_dir at your own "
                       "private data directory.",
           "data_dir": "templates/data" if with_templates else "data"}
    if not with_templates: os.makedirs(os.path.join(target, "data"), exist_ok=True)
    with open(os.path.join(target, config.CONFIG_NAME), "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2); f.write("\n")

def _what(kind): return kind if kind.startswith("identifier") else "private " + kind

def scan(target, tokens):
    """[hit strings] for every private token in a copied file's path or text."""
    sc, hits = pt.Scanner(tokens), []
    for d, dirs, names in os.walk(target):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__")
        for n in sorted(names):
            p = os.path.join(d, n); rel = os.path.relpath(p, target).replace(os.sep, "/")
            if rel == config.CONFIG_NAME: continue                  # written by this tool from fixed text
            hits += [f"{rel}: {_what(k)} in the file name: {m!r}" for _, k, m in sc.scan_text(rel)]
            try:
                with open(p, encoding="utf-8") as f: text = f.read()
            except UnicodeDecodeError:
                hits.append(f"{rel}: not UTF-8 text, cannot be scanned"); continue
            in_tests = rel.split("/")[0] == "tests"                 # synthetic identifier-shaped fixtures live there
            hits += [f"{rel}:{i}: {_what(k)} {m!r}" for i, k, m in sc.scan_text(text)]   # tokens: always the original text
            if not in_tests:                                        # identifiers: workflow templates' action pins masked
                hits += [f"{rel}:{i}: {_what(k)} {m!r}" for i, k, m in sc.scan_text(pt.mask_action_pins(rel, text), forbidden=True)
                         if k.startswith("identifier")]
    return hits

def run_tests(target):
    env = dict(os.environ, MEMORY_ROOT=target, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=target, env=env,
                       capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr)

def export(target, with_templates=False, out=print, allow_no_data=False):
    """Returns 0 on success, 1 on any hit or test failure (the copy is then removed), 2 on a bad target or a failed
    precondition (no data layer without allow_no_data, git unavailable, a symbolic link); nothing is copied on 2."""
    target = os.path.abspath(target)
    if os.path.islink(target): out(f"target must not be a symbolic link: {target}"); return 2
    if os.path.exists(target) and (not os.path.isdir(target) or os.listdir(target)):
        out(f"target must be an empty or new directory: {target}"); return 2
    for inside in (config.root(), config.FRAMEWORK_DIR):
        if os.path.realpath(target).startswith(os.path.realpath(inside) + os.sep):
            out(f"target must be outside the repository: {target}"); return 2
    cfg = config.load_config()
    if not pt.real_data(cfg) and not allow_no_data:
        out("no data layer is configured in the source repository, so the token scan would have nothing to look for; "
            "run from the combined repository, or pass --allow-no-data to export without it"); return 2
    try: rels = tracked_files()
    except ExportError as e: out(str(e)); return 2
    copy_framework(target, rels); write_config(target, with_templates)
    copied = sum(len(n) for _, _, n in os.walk(target))
    tokens = pt.build(cfg)
    counts = {k: len(v) for k, v in tokens.items()}
    if pt.real_data(cfg): out(f"private tokens from the source data layer: {counts}")
    else: out("no data layer in the source repository: no private tokens to scan for")
    hits = scan(target, tokens)
    for h in hits: out("HIT " + h)
    code, log = run_tests(target)
    summary = [l for l in log.strip().split("\n") if l.startswith(("Ran ", "OK", "FAILED"))]
    if code: out(log.strip())
    out(f"copied {copied} files to {target}; "
        f"{len(hits)} scan hits; tests: {' '.join(summary) or 'no output'}")
    if hits or code:                    # the target was empty or new, so nothing of the caller's is removed
        shutil.rmtree(target, ignore_errors=True)
        if os.path.exists(target): out(f"export failed, and {target} could not be removed: delete it by hand")
        else: out(f"export failed: removed {target} so no flagged copy is left behind")
        return 1
    return 0

def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    flags = {a for a in argv[1:] if a.startswith("--")}
    if len(args) != 1 or flags - {"--with-templates", "--allow-no-data"}: print(__doc__); return 2
    return export(args[0], with_templates="--with-templates" in flags, allow_no_data="--allow-no-data" in flags)

if __name__ == "__main__":
    sys.exit(main(sys.argv))
