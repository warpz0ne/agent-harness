# agents-config

A small reader for the `agents.yml` file at the root of a consuming project. It uses the Python standard library only. The scripts in this repository, such as `scripts/kit_check.py`, import it by a relative path, and other tools may copy the parser.

```bash
python3 agents_config.py check [--root DIR]        # validate; exit 0 ok, 1 invalid, 2 usage error
python3 agents_config.py show [--root DIR] [--json] # print the values, with defaults filled in
```

## The file format

The file is a restricted YAML subset. It has nested mappings by two-space indentation, scalar values only (`true`, `false`, whole numbers, and bare or quoted strings), and `#` comments. Lists, anchors and multi-line strings are rejected.

```yaml
schema: 1
harness:
  use_ours: true
  contract: 1
  memory_rules: true
template:
  use_ours: true
memory:
  use_our_kit: false
  store: example-org/example-memory
  contract: 1
```

The keys `harness.contract_minor_seen` and `memory.contract_minor_seen` are optional. Missing keys take these defaults: `harness.use_ours` true, `harness.contract` 1, `harness.memory_rules` false, `harness.agents_merge_on_green` false, `template.use_ours` true, `memory.use_our_kit` false, `memory.store` empty, and `memory.contract` 1. Unknown keys and a `schema` other than 1 are errors.

## Rules

- When `harness.use_ours` is false, `harness.memory_rules` and `harness.agents_merge_on_green` are ignored and count as false.
- `harness.agents_merge_on_green` is the owner's opt-in that lets an agent merge a pull request once every required check is SUCCESS on its head ([docs/ci-and-merge.md](../../docs/ci-and-merge.md)). Off, the base rule stands: never merge your own pull request.
- When the effective memory rules are on, `memory.store` is required and must look like `owner/name`.
- A directory without an `agents.yml` file passes `check`, because projects without the file keep the legacy behaviour. The command `show` fails there.

The meaning of each key is described in [docs/owner-memory-contract.md](../../docs/owner-memory-contract.md).
