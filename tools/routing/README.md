# routing

Layered routing rules, so a consuming repo keeps only its own overrides. Python 3.9+; PyYAML is needed to read YAML files (the kit defaults are YAML); JSON files need nothing extra.

```bash
python3 routing.py check                          # validate; prints one ok line
python3 routing.py show [--json] [--task KIND]    # effective rules (or the lanes for one task kind)
python3 routing.py overrides                      # every temporary override and its state
```
Global options go before the command: `--defaults PATH`, `--rules PATH`, `--today YYYY-MM-DD` (for tests). Exit 0 ok, 1 invalid rules, 2 usage error.

Layers, lowest first: the kit defaults (`examples/routing.example.yaml`), your local file (overrides only), then the active temporary overrides in list order. Mappings merge deeply and the later layer wins; lists and scalars are replaced, not appended; a `null` value deletes the key. After merging, the vendor rule is checked for the base lanes and for every entry under `overrides:`: reviewer and tester vendors differ from the builder's (extra lane roles are not checked). Files over 256 KiB are refused.

| Setting | Environment | Harness config key | Default |
|---|---|---|---|
| Local routing file | `HARNESS_ROUTING` | `routing` | `./routing.yaml` if it exists, else defaults only |
| Time zone (IANA name) | `HARNESS_TZ` | `tz` | `UTC` |

A relative path in the config's `routing` key or in `$HARNESS_ROUTING` is resolved against the current directory. `--rules PATH` beats the environment, which beats the config key, which beats `./routing.yaml`. The harness config is `$HARNESS_CONFIG`, else `~/.harness/config.json` if it exists (a JSON object; a malformed file is ignored with one warning).

## temporary_overrides

An optional top-level list in the local file. Every key is required.

```yaml
temporary_overrides:
  - id: example-heavy-builder          # [a-z0-9-], starts with a letter or digit, up to 40 characters
    reason: "release week needs a stronger builder"
    decided: "decisions/2026-01-01.md#1"   # where the decision is recorded
    since: 2026-01-01                  # ISO date
    expires: 2026-01-15                # ISO date strictly after since, or null for "until revoked"
    set:                               # merged on top of the effective rules
      lanes: { builder: { effort: high } }
```
An entry is active when `since <= today` and (`expires` is null or `today < expires`), with today taken in the configured time zone. Expired and future entries are ignored but still listed by `overrides`. `expires: null` means the override stays active until someone revokes it, so `overrides` always shows it as "until revoked". A missing or invalid field fails validation, naming the entry id and the field.

To revert, delete the entry (its history stays in version control and in the decision it points to).
