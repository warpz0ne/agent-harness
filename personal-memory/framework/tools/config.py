"""Where the data lives (stdlib only). The ONLY place the framework learns about the data layer.

The framework (tools, tests, schema, docs) holds no personal values. Everything owner-specific sits in a
data directory, and one small JSON file, memory.config.json, says where that directory is and what the
files in it are called. Every tool resolves its paths through this module; none hard-codes a data path.

Lookup order for the repository root (the directory that holds memory.config.json):
  1. the MEMORY_ROOT environment variable, if set;
  2. the framework directory itself (standalone framework checkout);
  3. its parent (framework/ inside a memory repository);
  4. otherwise the framework directory, with the defaults below (an empty data directory is valid).

memory.config.json fields (all optional; defaults in DEFAULTS):
  data_dir               directory of the data layer, relative to the root
  owner_label            how documents and messages refer to the person the memory is about
  files                  names of the data files, relative to data_dir (keys in DEFAULTS["files"])
  pointer_files          root-relative files that must point at the ethos section and not copy it
  generic_root_files     root-relative files outside the framework that the guard test scans as well
  allowed_email_literals address-shaped strings the raw-email check ignores (e.g. a role address of a product)
  private_tokens_extra   extra names the framework guard test must never find in a framework file
  manifest               name of the checksum file, relative to the root
  search_index           the derived search index, relative to the root (rebuildable; never committed)
  search                 {"embeddings": {"enabled": false, "module": null}}: optional local embeddings hook
                         (tools/search.py); off by default, and the framework never calls a network service
  stale_after_days       age limits by memory class for the stale report (tools/stale_report.py)

CLI:  python3 framework/tools/config.py        print the resolved root, data directory and file paths
"""
import json, os, sys

FRAMEWORK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_NAME = "memory.config.json"
DEFAULTS = {
    "data_dir": "data",
    "owner_label": "the owner",
    "files": {
        "facts": "FACTS.jsonl",
        "document_index": "DOCUMENT_INDEX.jsonl",
        "nodes": "graph/NODES.jsonl",
        "edges": "graph/EDGES.jsonl",
        "deadlines": "DEADLINES.jsonl",
        "journal": "decisions/JOURNAL.jsonl",
        "conflicts": "CONFLICTS.md",
        "conflicts_pending": "conflicts-pending.json",
        "family": "FAMILY.md",
        "owner_rules": "OWNER.md",
        "inbox_triage": "INBOX_TRIAGE.json",
        "scan_acknowledged": "SCAN-ACKNOWLEDGED.jsonl",
        "sensitive_policy": "SENSITIVE_POLICY.json",
        "eval_questions": "eval/QUESTIONS.jsonl",
    },
    "pointer_files": [],
    "generic_root_files": [],
    "allowed_email_literals": [],
    "private_tokens_extra": [],
    "manifest": "MANIFEST.sha256",
    "search_index": ".memory-index/search.sqlite",
    "search": {"embeddings": {"enabled": False, "module": None}},
    "stale_after_days": {"semantic": 365, "rule": 365},
}

def root():
    """The repository root: where memory.config.json is, or the framework directory when there is none."""
    env = os.environ.get("MEMORY_ROOT")
    if env: return os.path.abspath(env)
    for cand in (FRAMEWORK_DIR, os.path.dirname(FRAMEWORK_DIR)):
        if os.path.isfile(os.path.join(cand, CONFIG_NAME)): return cand
    return FRAMEWORK_DIR

def load_config():
    """DEFAULTS overlaid with memory.config.json (if present). Unknown keys are kept; "files" merges key by key."""
    cfg = json.loads(json.dumps(DEFAULTS))
    p = os.path.join(root(), CONFIG_NAME)
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f: user = json.load(f)
        if not isinstance(user, dict): raise ValueError(f"{CONFIG_NAME} must hold a JSON object")
        for k, v in user.items():
            if k in ("files", "stale_after_days") and isinstance(v, dict): cfg[k].update(v)
            else: cfg[k] = v
    return cfg

def data_dir(cfg=None):
    cfg = cfg or load_config()
    return os.path.normpath(os.path.join(root(), cfg["data_dir"]))

def has_data(cfg=None):
    """True when the configured data directory exists and holds at least one file."""
    d = data_dir(cfg)
    return os.path.isdir(d) and any(fs for _, _, fs in os.walk(d))

def path(key, cfg=None):
    """Absolute path of a named data file (a key of files)."""
    cfg = cfg or load_config()
    return os.path.join(data_dir(cfg), cfg["files"][key])

def rel(key, cfg=None):
    """The same path relative to the root, for messages."""
    return os.path.relpath(path(key, cfg), root())

def paths(cfg=None):
    cfg = cfg or load_config()
    return {k: path(k, cfg) for k in cfg["files"]}

if __name__ == "__main__":
    c = load_config()
    print("root      ", root())
    print("data_dir  ", data_dir(c), "" if has_data(c) else "(empty or absent)")
    for k in sorted(c["files"]): print(f"{k:<18}{rel(k, c)}")
    sys.exit(0)
