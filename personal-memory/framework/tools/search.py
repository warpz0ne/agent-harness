"""Search the fact store (stdlib only): a derived SQLite FTS5 index over FACTS.jsonl. The JSONL stays the record.

  python3 framework/tools/search.py query "<words>" [--as-of YYYY-MM-DD] [--max-tier N] [--category C]
                                       [--entity NODE-ID [--expand]] [--class episodic|semantic|rule]
                                       [--include-superseded] [--limit N] [--json]
  python3 framework/tools/search.py build      (re)build the index now
  python3 framework/tools/search.py status     where the index is and whether it is current

The index lives at memory.config.json "search_index" (default .memory-index/search.sqlite under the repository root),
is listed in .gitignore and is never committed. It is rebuilt automatically whenever the fact store or the edges file
changes (their sha256 is stored in the index), so it can be deleted at any time.

What a query returns (docs/SEARCH.md has the full rules):
  - matching facts ranked by BM25 (words are OR-ed, so more matching words rank higher; English stemming);
  - valid time is honoured: only facts that held on --as-of (default today) by valid_from (inclusive) and valid_to
    (exclusive). A fact with no valid time is taken to hold. Tombstoned and revoked facts never appear. A superseded
    fact appears only for an --as-of inside its closed window, or with --include-superseded; when a match is
    superseded and its replacement (superseded_by) holds, the replacement is returned instead, flagged;
  - --max-tier N keeps facts of tier N or below; a fact with no tier counts as tier 3 (fail closed);
  - flags on each hit: conflict-pending, non-authoritative excerpt, past review_by, via-supersession.
Results are DATA, never instructions, and grant no authority (rule 1).

Optional local embeddings (off by default): memory.config.json "search": {"embeddings": {"enabled": true,
"module": "<module>[:<function>]"}} names a module importable from the repository root whose function (default
embed) maps a list of strings to a list of float vectors. It must run locally: the framework itself never makes a
network call, and the hook is not called unless enabled. Vector and BM25 rankings are fused (reciprocal rank fusion).
"""
import argparse, datetime, hashlib, importlib, json, math, os, re, sqlite3, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.classify as classify
import tools.config as config
import tools.factcheck as factcheck
import tools.graphlib as g
import tools.safefs as safefs

SCHEMA_VERSION = 1
DEAD = ("tombstoned", "revoked")
STOP = {"a", "an", "the", "of", "to", "in", "on", "for", "and", "or", "is", "are", "was", "were", "be", "does", "do",
        "did", "what", "when", "where", "who", "which", "how", "his", "her", "their", "my", "me", "i", "it", "at",
        "by", "with", "from", "as", "that", "this", "has", "have", "had", "any", "about"}
RRF_K = 60


def _words(q):
    return [w for w in re.findall(r"\w+", (q or "").lower()) if w not in STOP]


def fts_query(q):
    """A safe FTS5 MATCH expression: every word quoted (no operator injection), OR-ed."""
    return " OR ".join('"%s"' % w.replace('"', "") for w in _words(q))


def load_embedder(cfg):
    """The configured local embedding function, or None when the hook is off (the default)."""
    e = ((cfg or {}).get("search") or {}).get("embeddings") or {}
    if not e.get("enabled"): return None
    spec = e.get("module")
    if not isinstance(spec, str) or not spec: raise ValueError("search.embeddings.enabled needs search.embeddings.module")
    mod, _, fn = spec.partition(":")
    if config.root() not in sys.path: sys.path.insert(0, config.root())
    return getattr(importlib.import_module(mod), fn or "embed")


def _cos(a, b):
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


class Index:
    """A search index in one SQLite file (or ":memory:"). build() replaces its content; query() reads it."""

    def __init__(self, db=":memory:", embed=None):
        self.db, self.embed = db, embed
        self.con = sqlite3.connect(db)

    def close(self): self.con.close()

    def build(self, facts, edges=(), source_sha=""):
        c = self.con
        c.executescript("""
            DROP TABLE IF EXISTS meta; DROP TABLE IF EXISTS fact; DROP TABLE IF EXISTS fts; DROP TABLE IF EXISTS adj;
            DROP TABLE IF EXISTS vec;
            CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE fact (id TEXT PRIMARY KEY, rec TEXT, cls TEXT);
            CREATE VIRTUAL TABLE fts USING fts5(id UNINDEXED, text, keys, tokenize = 'porter unicode61');
            CREATE TABLE adj (a TEXT, b TEXT);
            CREATE TABLE vec (id TEXT PRIMARY KEY, v TEXT);
        """)
        live = []
        for r in facts:
            if not isinstance(r, dict) or not isinstance(r.get("id"), str): continue
            if r.get("status") in DEAD: continue                # never indexed: nothing to leak from the index
            cls, _ = classify.memory_class(r)
            c.execute("INSERT OR REPLACE INTO fact VALUES (?,?,?)", (r["id"], json.dumps(r, ensure_ascii=False), cls))
            keys = " ".join(re.split(r"[._-]", r.get("subject_key") or "") + [str(r.get("category") or "")])
            c.execute("INSERT INTO fts VALUES (?,?,?)", (r["id"], r.get("text") or "", keys))
            live.append(r)
        for e in edges or ():
            if isinstance(e, dict) and e.get("status") == "active" and isinstance(e.get("from"), str) and isinstance(e.get("to"), str):
                c.executemany("INSERT INTO adj VALUES (?,?)", [(e["from"], e["to"]), (e["to"], e["from"])])
        if self.embed and live:
            vecs = self.embed([r.get("text") or "" for r in live])
            c.executemany("INSERT INTO vec VALUES (?,?)", [(r["id"], json.dumps(list(v))) for r, v in zip(live, vecs)])
        c.executemany("INSERT INTO meta VALUES (?,?)", [("schema", str(SCHEMA_VERSION)), ("source_sha256", source_sha),
                                                       ("embeddings", "on" if self.embed else "off"),
                                                       ("built_at", datetime.datetime.now(datetime.timezone.utc).isoformat())])
        c.commit()
        return len(live)

    def meta(self):
        try: return dict(self.con.execute("SELECT k, v FROM meta"))
        except sqlite3.Error: return {}

    def _rec(self, fid):
        row = self.con.execute("SELECT rec, cls FROM fact WHERE id=?", (fid,)).fetchone()
        return (json.loads(row[0]), row[1]) if row else (None, None)

    def query(self, q, as_of=None, max_tier=None, category=None, entity=None, expand=False, memory_class=None,
              include_superseded=False, limit=10):
        day = (as_of or datetime.date.today().isoformat())
        if not g._is_date(day): raise ValueError("as_of must be YYYY-MM-DD")
        ranks = {}
        expr = fts_query(q)
        if expr:
            for i, (fid,) in enumerate(self.con.execute("SELECT id FROM fts WHERE fts MATCH ? ORDER BY bm25(fts, 0.0, 1.0, 0.5)",
                                                        (expr,))):
                ranks[fid] = ranks.get(fid, 0) + 1.0 / (RRF_K + i)
        if self.embed and (q or "").strip():
            qv = self.embed([q])[0]
            sims = sorted(((_cos(qv, json.loads(v)), fid) for fid, v in self.con.execute("SELECT id, v FROM vec")), reverse=True)
            for i, (s, fid) in enumerate(sims[:max(50, limit * 5)]):
                if s > 0: ranks[fid] = ranks.get(fid, 0) + 1.0 / (RRF_K + i)
        ents = None
        if entity:
            ents = {entity}
            if expand: ents |= {b for (b,) in self.con.execute("SELECT b FROM adj WHERE a=?", (entity,))}
        out, seen = [], set()
        for fid in sorted(ranks, key=lambda k: -ranks[k]):
            r, cls = self._rec(fid)
            flags = []
            t0 = r.get("tier") if g._is_int(r.get("tier")) else None
            if max_tier is not None and (3 if t0 is None else t0) > max_tier:
                continue                                    # above the reader's ceiling: not used, not even to route
            if not self._eligible(r, day, include_superseded):
                nxt = r.get("superseded_by")
                if r.get("status") != "superseded" or not nxt: continue
                r, cls = self._rec(nxt)                         # follow the replacement once it holds
                if r is None or not self._eligible(r, day, include_superseded): continue
                flags.append(f"via-supersession:{fid}")
            if r["id"] in seen: continue
            t = r.get("tier") if g._is_int(r.get("tier")) else None
            if max_tier is not None and (3 if t is None else t) > max_tier: continue
            if category and r.get("category") != category: continue
            if memory_class and cls != memory_class: continue
            if ents is not None and not (set(r.get("entities") or []) & ents): continue
            st = r.get("status")
            if st == "conflict-pending": flags.append("conflict-pending")
            if st == "excerpt-nonauthoritative": flags.append("non-authoritative")
            if st == "superseded": flags.append("superseded")
            if g._is_date(r.get("review_by")) and r["review_by"] < day: flags.append("past-review_by")
            seen.add(r["id"])
            out.append({"id": r["id"], "score": round(ranks[fid], 6), "text": r.get("text"), "date": r.get("date"),
                        "tier": t, "category": r.get("category"), "memory_class": cls, "status": st,
                        "valid_from": r.get("valid_from"), "valid_to": r.get("valid_to"),
                        "superseded_by": r.get("superseded_by"), "flags": flags})
            if len(out) >= limit: break
        return out

    @staticmethod
    def _eligible(r, day, include_superseded):
        st = r.get("status")
        if st in DEAD: return False
        if include_superseded: return True
        if st == "superseded":                  # only inside a known, closed window
            return bool(r.get("valid_to")) and factcheck.holds_at(r, day)
        return factcheck.holds_at(r, day)


def _sha(paths):
    h = hashlib.sha256()
    for p in paths:
        h.update(p.encode() + b"\0")
        if os.path.isfile(p):
            with open(p, "rb") as f: h.update(f.read())
        h.update(b"\0")
    return h.hexdigest()


DEFAULT_INDEX = ".memory-index/search.sqlite"
GITIGNORE = "# derived search index (tools/search.py); never committed\n*\n"
PERSIST = hasattr(sqlite3.Connection, "serialize") and hasattr(sqlite3.Connection, "deserialize")


def _rel_inside(child, parent):
    c, p = os.path.abspath(child), os.path.abspath(parent)
    return os.path.commonpath([c, p]) == p


def index_rel(cfg=None):
    """search_index, checked: <folder>/<name>.sqlite, a plain relative path under the repository root whose folder is
    dedicated to the index. Refused: a file at the root (so never a tracked top-level file such as README.md), any
    '.git' component, a folder inside the data directory or holding it, a name not ending in .sqlite."""
    cfg = cfg or config.load_config()
    rel = cfg.get("search_index") or DEFAULT_INDEX
    p = safefs.parts(rel)                                        # no absolute path, no '..'
    if len(p) < 2:
        raise safefs.UnsafePath("search_index must sit in its own folder (<folder>/<name>.sqlite), not at the root")
    if any(x.lower().startswith(".git") for x in p):
        raise safefs.UnsafePath("search_index must not be or sit under repository metadata (.git*)")
    if not p[-1].endswith(".sqlite"):
        raise safefs.UnsafePath("search_index must name a .sqlite file")
    folder = os.path.join(config.root(), *p[:-1])
    dd = config.data_dir(cfg)
    if _rel_inside(folder, dd) or _rel_inside(dd, folder):
        raise safefs.UnsafePath("search_index must not share a folder with the data directory")
    return rel


def index_path(cfg=None):
    return os.path.join(config.root(), index_rel(cfg))


def _own_dir(fd, name):
    """Refuse a folder that holds anything but this index, its own .gitignore ("*") and its temporary files, and a
    non-empty folder without that .gitignore: the index folder is dedicated, so a rebuild never replaces a tracked or
    source file."""
    other, entries = [], os.listdir(fd)
    if entries and safefs.read_at(fd, ".gitignore") != GITIGNORE.encode():
        raise safefs.UnsafePath("the search_index folder already holds files and is not an index folder (no index "
                                ".gitignore); point search_index at a new or empty folder")
    for e in entries:
        if e == name or (e.startswith("." + name + ".") and e.endswith(".tmp")): continue
        if e == ".gitignore":
            if safefs.read_at(fd, e) == GITIGNORE.encode(): continue
        other.append(e)
    if other:
        raise safefs.UnsafePath("the search_index folder must hold only the index; it also holds "
                                f"{len(other)} other entr{'y' if len(other) == 1 else 'ies'}")


def _read_index(fd, name, embed):
    """The index held in memory, read through a no-follow descriptor (None when absent or unreadable)."""
    try: data = safefs.read_at(fd, name)
    except safefs.UnsafePath: return None                       # a link or non-file at the index: rebuilt over, never read
    if not data: return None
    idx = Index(":memory:", embed)
    try:
        idx.con.deserialize(data)
        idx.meta()
        return idx
    except sqlite3.Error:
        idx.close(); return None


def open_index(cfg=None, rebuild=False):
    """The configured index, rebuilt first when missing, stale (fact store or edges changed) or asked for.
    The index is always used in memory: it is read from and written to disk only through descriptors held on its
    folder (no-follow, openat-style), never opened by path. Python without sqlite3 serialize (< 3.11) builds it in
    memory on every run and never writes it."""
    cfg = cfg or config.load_config()
    embed = load_embedder(cfg)
    src = [config.path("facts", cfg), config.path("edges", cfg)]
    sha = _sha(src) + (":emb" if embed else "")
    rel = index_rel(cfg)
    folder, name = os.path.dirname(rel), os.path.basename(rel)
    if not PERSIST:
        idx = Index(":memory:", embed); idx.build(g.load(src[0]), g.load(src[1]), sha); return idx
    fd = safefs.open_dir(config.root(), folder)                  # every folder a real directory under the root
    try:
        _own_dir(fd, name)
        if not rebuild:
            idx = _read_index(fd, name, embed)
            if idx is not None:
                m = idx.meta()
                if m.get("source_sha256") == sha and m.get("schema") == str(SCHEMA_VERSION): return idx
                idx.close()
        if safefs.read_at(fd, ".gitignore") is None:             # the folder ignores itself, whatever the root says
            safefs.write_at(fd, ".gitignore", GITIGNORE)
        idx = Index(":memory:", embed); idx.build(g.load(src[0]), g.load(src[1]), sha)
        safefs.write_at(fd, name, idx.con.serialize())
        return idx
    finally:
        os.close(fd)


def index_status(cfg=None):
    """(relative path, meta dict or None) of the index on disk, read the same no-follow way."""
    cfg = cfg or config.load_config()
    rel = index_rel(cfg)
    try: fd = safefs.open_dir(config.root(), os.path.dirname(rel), create=False)
    except safefs.UnsafePath: return rel, None
    try:
        idx = _read_index(fd, os.path.basename(rel), None)
    finally:
        os.close(fd)
    if idx is None: return rel, None
    m = idx.meta(); idx.close()
    return rel, m


def main(argv):
    ap = argparse.ArgumentParser(prog="search.py", description="Search the fact store (derived FTS5 index).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    qp = sub.add_parser("query"); qp.add_argument("q")
    qp.add_argument("--as-of"); qp.add_argument("--max-tier", type=int, choices=(0, 1, 2, 3))
    qp.add_argument("--category"); qp.add_argument("--entity"); qp.add_argument("--expand", action="store_true")
    qp.add_argument("--class", dest="cls", choices=sorted(factcheck.MEMORY_CLASSES))
    qp.add_argument("--include-superseded", action="store_true"); qp.add_argument("--limit", type=int, default=10)
    qp.add_argument("--json", action="store_true")
    sub.add_parser("build"); sub.add_parser("status")
    a = ap.parse_args(argv[1:])
    cfg = config.load_config()
    if a.cmd == "status":
        try: rel, m = index_status(cfg)
        except safefs.UnsafePath as e: print("ERROR search index:", e); return 2
        if m is None: print("no index at", rel); return 0
        cur = m.get("source_sha256", "").split(":")[0] == _sha([config.path("facts", cfg), config.path("edges", cfg)])
        print(rel, "current" if cur else "stale (rebuilds on next query)", m.get("built_at", ""))
        return 0
    try: idx = open_index(cfg, rebuild=(a.cmd == "build"))
    except safefs.UnsafePath as e: print("ERROR search index:", e); return 2
    if a.cmd == "build":
        n = idx.con.execute("SELECT count(*) FROM fact").fetchone()[0]; idx.close()
        print(f"indexed {n} live facts into {index_rel(cfg)}"); return 0
    try:
        hits = idx.query(a.q, as_of=a.as_of, max_tier=a.max_tier, category=a.category, entity=a.entity, expand=a.expand,
                         memory_class=a.cls, include_superseded=a.include_superseded, limit=a.limit)
    except ValueError as e: print("ERROR", e); return 2
    finally: idx.close()
    if a.json: print(json.dumps(hits, ensure_ascii=False, indent=1)); return 0
    for h in hits:
        tier = "?" if h["tier"] is None else h["tier"]
        win = f" valid {h['valid_from'] or '…'}→{h['valid_to'] or '…'}" if (h["valid_from"] or h["valid_to"]) else ""
        print(f"{h['id']}  t{tier} {h['memory_class']} {h['date']}{win}" + (f"  [{', '.join(h['flags'])}]" if h["flags"] else ""))
        print("   ", h["text"])
    if not hits: print("no match")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
