"""Regenerate the checksum manifest (MANIFEST.sha256) for the whole repository.

Run from the repository root:
    python3 framework/tools/update_manifest.py
    sha256sum -c MANIFEST.sha256

Tracked set: every file version control knows about or would add (tracked files plus new files that are
not ignored), framework and data alike, except the manifest itself. Nothing needs editing here when a
file is added. Outside a version-controlled checkout, every file under the root is used instead
(hidden directories and __pycache__ skipped). The root and the manifest name come from tools/config.py.
"""
import hashlib, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()

def tracked_files(root):
    """Root-relative paths (forward slashes), sorted."""
    try:
        out = subprocess.run(["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             capture_output=True, check=True).stdout.decode("utf-8")
        files = [f for f in out.split("\0") if f]
    except (OSError, subprocess.CalledProcessError):
        files = []
        for d, dirs, names in os.walk(root):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x != "__pycache__"]
            files += [os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/") for n in names]
    return sorted(f for f in files if os.path.isfile(os.path.join(root, f)))

def main():
    root = config.root()
    manifest = config.load_config()["manifest"]
    lines = [f"{sha256_file(os.path.join(root, rel))}  ./{rel}" for rel in tracked_files(root) if rel != manifest]
    with open(os.path.join(root, manifest), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {len(lines)} entries to {manifest}")

if __name__ == "__main__":
    main()
