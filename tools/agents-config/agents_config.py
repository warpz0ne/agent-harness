#!/usr/bin/env python3
"""agents-config: read and validate a project's agents.yml (stdlib only).

  python3 agents_config.py check [--root DIR]
  python3 agents_config.py show [--root DIR] [--json]

agents.yml uses a restricted YAML subset: nested mappings by two-space indentation, scalar values only
(true, false, integers, bare or quoted strings) and `#` comments. No lists, anchors or multi-line strings.
Exit 0 when valid, 1 when invalid, 2 on a usage error.
"""
import argparse, json, os, re, sys

FILE = "agents.yml"
STORE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*")
INT_RE = re.compile(r"-?\d+")
KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
MAX_BYTES = 64 * 1024

# section -> key -> (type, default). A default of None means the key is optional and has no value.
SCHEMA = {
    "harness": {"use_ours": (bool, True), "contract": (int, 1), "contract_minor_seen": (int, None), "memory_rules": (bool, False),
                "agents_merge_on_green": (bool, False)},
    "template": {"use_ours": (bool, True)},
    "memory": {"use_our_kit": (bool, False), "store": (str, ""), "contract": (int, 1), "contract_minor_seen": (int, None)},
}


class ConfigError(Exception):
    pass


def strip_comment(line):
    """Remove a trailing `#` comment that is not inside quotes."""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def scalar(raw, lineno):
    """One scalar value: a quoted or bare string, true, false or a whole number. Raises ConfigError on lists and anchors."""
    v = raw.strip()
    if v == "":
        return ""
    if v[0] in "\"'":
        if len(v) < 2 or v[-1] != v[0]:
            raise ConfigError("line %d: unterminated quoted string" % lineno)
        return v[1:-1]
    if v[0] in "[{&*|>!":
        raise ConfigError("line %d: lists, anchors and multi-line strings are not supported" % lineno)
    if v == "true":
        return True
    if v == "false":
        return False
    if INT_RE.fullmatch(v):
        return int(v)
    return v


def parse(text):
    """Parse the restricted YAML subset into nested dicts."""
    root = {}
    stack = [(0, root)]      # (indent of this mapping's keys, mapping)
    last = None              # (key, mapping, indent) of the latest key written with no value
    for n, raw in enumerate(text.splitlines(), 1):
        line = strip_comment(raw).rstrip()
        if not line.strip():
            continue
        lead = line[: len(line) - len(line.lstrip())]
        if "\t" in lead:
            raise ConfigError("line %d: tabs are not allowed for indentation" % n)
        indent = len(lead)
        if indent % 2:
            raise ConfigError("line %d: indentation must use multiples of two spaces" % n)
        body = line.strip()
        if body.startswith("-"):
            raise ConfigError("line %d: lists are not supported" % n)
        key, sep, rest = body.partition(":")
        if not sep or (rest and not rest.startswith(" ")):
            raise ConfigError("line %d: expected `key: value`" % n)
        key = key.strip()
        if not KEY_RE.fullmatch(key):
            raise ConfigError("line %d: invalid key" % n)
        if last is not None and indent == last[2] + 2:
            child = {}
            last[1][last[0]] = child
            stack.append((indent, child))
        last = None
        while stack[-1][0] > indent:
            stack.pop()
        if stack[-1][0] != indent:
            raise ConfigError("line %d: bad indentation" % n)
        mapping = stack[-1][1]
        if key in mapping:
            raise ConfigError("line %d: duplicate key %s" % (n, key))
        if rest.strip() == "":
            mapping[key] = ""
            last = (key, mapping, indent)
        else:
            mapping[key] = scalar(rest, n)
    return root


def validate(data):
    """Return the validated config with defaults filled in. Raises ConfigError with a plain message."""
    allowed = {"schema"} | set(SCHEMA)
    for k in data:
        if k not in allowed:
            raise ConfigError("unknown top-level key: %s" % k)
    if isinstance(data.get("schema"), bool) or data.get("schema") != 1:
        raise ConfigError("schema must be 1")
    cfg = {"schema": 1}
    for section, keys in SCHEMA.items():
        raw = data.get(section, {})
        if raw == "":
            raw = {}
        if not isinstance(raw, dict):
            raise ConfigError("%s must be a mapping" % section)
        for k in raw:
            if k not in keys:
                raise ConfigError("unknown key: %s.%s" % (section, k))
        out = {}
        for k, (typ, default) in keys.items():
            if k not in raw:
                if default is not None:
                    out[k] = default
                continue
            v = raw[k]
            if typ is bool and not isinstance(v, bool):
                raise ConfigError("%s.%s must be true or false" % (section, k))
            if typ is int and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
                raise ConfigError("%s.%s must be a whole number" % (section, k))
            if typ is str and (isinstance(v, bool) or not isinstance(v, (str, int))):
                raise ConfigError("%s.%s must be text" % (section, k))
            out[k] = str(v) if typ is str else v
        cfg[section] = out
    return cfg


def effective(cfg):
    """The settings that apply: memory_rules and agents_merge_on_green are false whenever harness.use_ours is false."""
    h = cfg["harness"]
    return {"memory_rules": bool(h["use_ours"] and h["memory_rules"]),
            "agents_merge_on_green": bool(h["use_ours"] and h["agents_merge_on_green"])}


def check_config(cfg):
    """Cross-field rules. Returns a list of problems (empty when fine)."""
    problems = []
    if effective(cfg)["memory_rules"]:
        store = cfg["memory"]["store"]
        if not store:
            problems.append("memory.store is required when harness.memory_rules is true")
        elif not STORE_RE.fullmatch(store):
            problems.append("memory.store must look like owner/name")
    return problems


def read_text(path):
    """Read a file of at most MAX_BYTES as UTF-8 text. Raises ConfigError naming only the file's base name."""
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError as e:
        raise ConfigError("cannot read %s: %s" % (os.path.basename(path), e.strerror))
    if len(raw) > MAX_BYTES:
        raise ConfigError("%s is larger than %d KiB" % (os.path.basename(path), MAX_BYTES // 1024))
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError("%s is not UTF-8 text" % os.path.basename(path))


def load(root):
    """Load, validate and cross-check <root>/agents.yml. Returns None when the file does not exist.
    Raises ConfigError when it is invalid."""
    path = os.path.join(root, FILE)
    if not os.path.isfile(path):
        return None
    cfg = validate(parse(read_text(path)))
    problems = check_config(cfg)
    if problems:
        raise ConfigError("; ".join(problems))
    return cfg


def flat_values(text, keys):
    """Read selected top-level scalar keys from a flat YAML file (for example .copier-answers.yml),
    ignoring every other line. Returns {key: value} for the keys found."""
    out = {}
    for n, raw in enumerate(text.splitlines(), 1):
        m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*):[ ]+(.*)", strip_comment(raw).rstrip())
        if m and m.group(1) in keys:
            try:
                out[m.group(1)] = scalar(m.group(2), n)
            except ConfigError:
                pass
    return out


def main(argv=None):
    """Command-line entry point for `check` and `show`. Returns 0 when valid, 1 when invalid, 2 on a usage error."""
    ap = argparse.ArgumentParser(prog="agents_config", description="Read and validate agents.yml.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--root", default=os.getcwd())
    s = sub.add_parser("show")
    s.add_argument("--root", default=os.getcwd())
    s.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        cfg = load(a.root)
    except ConfigError as e:
        print("agents_config: %s" % e, file=sys.stderr)
        return 1
    if cfg is None:
        if a.cmd == "check":
            print("agents_config: no agents.yml (legacy behaviour applies)")
            return 0
        print("agents_config: no agents.yml", file=sys.stderr)
        return 1
    eff = effective(cfg)
    if a.cmd == "check":
        print("agents_config: ok (memory rules %s)" % ("on" if eff["memory_rules"] else "off"))
    elif a.json:
        print(json.dumps({**cfg, "effective": eff}, indent=2, sort_keys=True))
    else:
        for section in ("harness", "template", "memory"):
            for k, v in cfg[section].items():
                print("%s.%s: %s" % (section, k, str(v).lower() if isinstance(v, bool) else v))
        print("effective memory rules: %s" % ("on" if eff["memory_rules"] else "off"))
        print("effective agents merge on green: %s" % ("on" if eff["agents_merge_on_green"] else "off"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
