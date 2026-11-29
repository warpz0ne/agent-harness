# routing

Layered routing rules, so a consuming repo keeps only its own overrides. Python 3.9+; PyYAML is needed to read YAML files (the kit defaults are YAML); JSON files need nothing extra.

```bash
python3 routing.py check                          # validate; prints one ok line
python3 routing.py show [--json] [--task KIND]    # effective rules (or the lanes for one task kind)
python3 routing.py overrides                      # every temporary override and its state
python3 routing.py fingerprint [--json]           # the routing revision (12 hex characters)
python3 routing.py ledger check                   # exit 1 when the revision is not the newest ledger row
python3 routing.py ledger add --source S --ref R --reason TEXT [--harness-version V]
```
Global options go before the command: `--defaults PATH`, `--rules PATH`, `--ledger PATH`, `--today YYYY-MM-DD` (for tests). Exit 0 ok, 1 invalid rules, 2 usage error.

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
An entry is active when `since <= today` and (`expires` is null or `today < expires`), with today taken in the configured time zone. A `since` date in the future is an error: `check`, `show` and `fingerprint` fail with a message naming the entry, and the entry must be committed on the day it should take effect, because routing never changes by date. An expired entry is an error: `check`, `show` and `fingerprint` fail with a message naming the entry, and the entry must be removed or have its expiry extended in a logged commit, because routing never changes silently by date. The `overrides` command still lists every entry, including expired and future ones, so a mistake can be found. `expires: null` means the override stays active until someone revokes it, so `overrides` always shows it as "until revoked". A missing or invalid field fails validation, naming the entry id and the field.

To revert, delete the entry (its history stays in version control and in the decision it points to).

## Routing revision and ledger

The command `fingerprint` prints the first 12 hex characters of the sha256 of the canonical JSON (sorted keys, no whitespace) of the routing-relevant part of the effective rules. That part is the `lanes`, `overrides`, `defaults` and `jev` keys when present, together with the ids and `set` blocks of the active temporary overrides. Comments, `decided`, `reason`, the budget and unknown keys do not change the revision. An override changes the revision in the commit that adds it (its `since` must not be later than that day), and in the commit that removes it; it never changes the revision by the passing of a date.

The ledger is a JSONL file kept in the consuming repo. Its path comes from `--ledger`, then `$HARNESS_ROUTING_LEDGER`, then the harness config key `routing_ledger`. There is no default, so each project chooses its own path, for example `ops/routing-ledger.jsonl`. Each line is one object with the fields `rev`, `since` (an ISO date), `source` (one of `card`, `manual`, `harness-release`, `initial`), `ref`, `reason` and `harness_version` (a string or `null`, but always present). Every row is validated when the ledger is read: all six fields must be present, `rev` must be 12 lowercase hex characters, `since` must be a real ISO date, `source` must be one of the four values, `ref` and `reason` must be non-empty strings, and a malformed row fails `ledger check` with its line number.

The command `ledger check` exits 1 when the current revision is not the revision of the newest ledger row, and prints a `routing.py ledger add --source manual --ref REF --reason WHY` command to run (with `--ledger` and its path shell-quoted when the path was given as a flag). Replace `REF` and `WHY`, quoting them for your shell, and use any one of the four sources. The command `ledger add` appends a row with the current revision and today's date, and refuses when the revision has not changed. Routing therefore changes only by a logged commit that carries both the rule change and its ledger row, and CI can run `ledger check` to enforce that.
