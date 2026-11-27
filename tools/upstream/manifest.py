#!/usr/bin/env python3
"""Generate or check UPSTREAM-MANIFEST.json at the root of this repository (stdlib only).

  python3 tools/upstream/manifest.py --write    # regenerate the file
  python3 tools/upstream/manifest.py --check    # exit 1 if the file is missing or stale (CI and the publisher)

The manifest lists every upstream-owned file per kind with its SHA-256, at the path a consumer repo keeps it:
  personal-memory   personal-memory/framework/**              -> framework/...
  project-template  project-template/template/** and tools/** -> template/..., tools/...
  harness           harness/**                                -> the same paths, without the harness/ prefix
Consumers pin the manifest's own SHA-256 in .upstream.json, so a moved tag or an edited manifest is refused.
"""
import os, sys
sys.dont_write_bytecode = True                   # never leave __pycache__ in the consumer's tree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upstream as up

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    root = ROOT
    if "--root" in argv:
        root = argv[argv.index("--root") + 1]
    want = up.dump_manifest(up.build_manifest(root))
    path = os.path.join(root, up.MANIFEST_NAME)
    if "--write" in argv:
        with open(path, "wb") as f:
            f.write(want)
        n = sum(len(k["files"]) for k in up.build_manifest(root)["kinds"].values())
        print(f"wrote {up.MANIFEST_NAME}: {n} files, sha256 {up.sha256_bytes(want)}")
        return 0
    if "--check" in argv:
        have = open(path, "rb").read() if os.path.exists(path) else b""
        if have != want:
            print(f"{up.MANIFEST_NAME} is missing or stale: run python3 tools/upstream/manifest.py --write")
            return 1
        print(f"{up.MANIFEST_NAME} up to date (sha256 {up.sha256_bytes(want)})")
        return 0
    sys.stdout.write(want.decode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
