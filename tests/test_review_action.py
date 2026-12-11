"""The cross-vendor review composite action (.github/actions/independent-review/action.yml) and its README.

Text checks only (standard library; PyYAML, when installed, also parses the file):
- third-party actions are pinned by a full commit SHA with a `# vX` comment;
- the 1Password references are inputs (op-openai-ref and op-gemini-ref, both required), never literals,
  and no vault or item name appears anywhere in the action;
- the only fallback is the optional xAI key (op-xai-ref), loaded in its own skippable step, and keys go only into the
  step that runs the review (never the shadow);
- the script path next to the action resolves to the trusted review script, and the caller lists reach the script;
- the shadow is off by default and has no default end date.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTION = ROOT / ".github" / "actions" / "independent-review" / "action.yml"
README = ROOT / ".github" / "actions" / "independent-review" / "README.md"
SCRIPT = ROOT / ".github" / "scripts" / "independent_review.py"
SHA_PIN = re.compile(r"^\s*(?:-\s*)?uses:\s*([\w.-]+/[\w./-]+)@([0-9a-f]{40})\s+#\s*v\d", re.M)


def uses_lines(text):
    return [m.group(1).strip() for m in re.finditer(r"^\s*(?:-\s*)?uses:\s*(\S+)", text, re.M)]


def input_block(text, name):
    """The text of one input of the action (up to the next input's header)."""
    return re.split(r"\n  [\w-]+:\n", text.split(f"\n  {name}:\n", 1)[1])[0]


def steps_of(text):
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    return re.split(r"\n    - name: ", code)


class ReviewAction(unittest.TestCase):
    def setUp(self):
        self.text = ACTION.read_text()

    def test_third_party_actions_pinned_by_sha(self):
        uses = uses_lines(self.text)
        self.assertTrue(uses)
        pinned = {m.group(1) for m in SHA_PIN.finditer(self.text)}
        for u in uses:
            with self.subTest(uses=u):
                self.assertFalse(u.startswith("./"), "the action uses no local action")
                self.assertIn(u.split("@", 1)[0], pinned, "pin by full commit SHA with a '# vX' comment")

    def test_refs_are_inputs_and_no_name_is_hard_coded(self):
        for m in re.finditer(r"op://(\S*)", self.text):
            self.assertTrue(m.group(1).startswith("<"), f"only a placeholder may follow op://, got {m.group(0)}")
        self.assertIn("OPENAI_API_KEY: ${{ inputs.op-openai-ref }}", self.text)
        self.assertIn("GEMINI_API_KEY: ${{ inputs.op-gemini-ref }}", self.text)

    def test_inputs_and_defaults(self):
        for name, required in (("op-service-account-token", True), ("op-openai-ref", True), ("op-gemini-ref", True),
                               ("github-token", True)):
            self.assertEqual("required: true" in input_block(self.text, name), required, name)
        for name in ("summary-globs", "never-send-globs", "shadow-until"):
            self.assertIn('default: ""', input_block(self.text, name), f"{name} defaults to empty")
        # a required reference is checked before any 1Password read
        self.assertIn('[ -z "$IN_OPENAI_REF" ]', self.text)
        self.assertIn('[ -z "$IN_GEMINI_REF" ]', self.text)
        self.assertLess(self.text.index("IN_OPENAI_REF\" ]"), self.text.index("1password/load-secrets-action"))

    def test_the_xai_fallback_is_optional_and_the_required_keys_cannot_be_skipped(self):
        steps = steps_of(self.text)
        required = [s for s in steps if "inputs.op-openai-ref }}" in s and "1password/load-secrets-action" in s]
        self.assertEqual(len(required), 1)
        self.assertNotIn("continue-on-error", required[0], "a missing required key must fail the job")
        self.assertNotIn("if:", required[0])
        self.assertNotIn("XAI_API_KEY", required[0], "the optional key has its own step")
        xai = [s for s in steps if "inputs.op-xai-ref }}" in s]
        self.assertEqual(len(xai), 1)
        self.assertIn("1password/load-secrets-action", xai[0])
        self.assertIn("id: xaikey", xai[0])
        self.assertIn("if: inputs.op-xai-ref != ''", xai[0])
        self.assertIn("continue-on-error: true", xai[0])
        self.assertIn("export-env: false", xai[0])
        users = [s for s in steps if "steps.xaikey.outputs.XAI_API_KEY" in s]
        self.assertEqual(len(users), 1, "the xAI key reaches one step only")
        self.assertTrue(users[0].startswith("Run the independent review"))
        shadow = [s for s in steps if s.startswith("Review-model trial shadow")]
        self.assertEqual(len(shadow), 1)
        self.assertNotIn("XAI", shadow[0])

    def test_keys_stay_out_of_the_job_environment(self):
        self.assertEqual(self.text.count("export-env: false"), 2)
        self.assertNotIn("export-env: true", self.text)
        self.assertNotIn("GITHUB_ENV", self.text)

    def test_runs_the_trusted_script_and_never_traces(self):
        self.assertIn('python3 -I "$script"', self.text)
        self.assertIn('script="$GITHUB_ACTION_PATH/../../scripts/independent_review.py"', self.text)
        self.assertIn('[ -L "$script" ]', self.text)   # a symlink is refused
        self.assertTrue((ACTION.parent / ".." / ".." / "scripts" / "independent_review.py").resolve().is_file())
        for block in re.findall(r"run: \|\n((?:        .*\n|\n)+)", self.text):
            with self.subTest(block=block[:40]):
                self.assertTrue(block.strip().startswith("set +x"))
        self.assertIn('exit "$rc"', self.text)
        self.assertNotIn("actions/checkout", self.text, "the action never checks out code, PR or otherwise")

    def test_env_names_are_the_ones_the_script_reads(self):
        script = SCRIPT.read_text()
        for name in ("PR_NUMBER", "GITHUB_TOKEN", "BOT_LOGIN", "GOV06_SIGNOFF", "REVIEW_BUILDER_VENDOR", "EVENT_ACTION",
                     "OPENAI_API_KEY", "GEMINI_API_KEY", "REVIEW_OPENAI_MODEL", "REVIEW_GEMINI_MODEL",
                     "XAI_API_KEY", "REVIEW_XAI_MODEL",
                     "REVIEW_SUMMARY_GLOBS", "REVIEW_NEVER_SEND_GLOBS"):
            with self.subTest(name=name):
                self.assertIn(name, self.text)
                self.assertIn(f'"{name}"', script)

    def test_caller_lists_reach_the_review_and_the_shadow(self):
        for step in steps_of(self.text):
            if step.startswith(("Run the independent review", "Review-model trial shadow")):
                self.assertIn("REVIEW_SUMMARY_GLOBS: ${{ inputs.summary-globs }}", step)
                self.assertIn("REVIEW_NEVER_SEND_GLOBS: ${{ inputs.never-send-globs }}", step)

    def test_arch_scope_input_reaches_the_review_and_the_shadow_and_defaults_to_the_bundle(self):
        self.assertIn('default: ""', input_block(self.text, "arch-scope"))
        self.assertNotIn("required: true", input_block(self.text, "arch-scope"))
        seen = 0
        for step in steps_of(self.text):
            if step.startswith(("Run the independent review", "Review-model trial shadow")):
                self.assertIn("REVIEW_ARCH_SCOPE: ${{ inputs.arch-scope }}", step)
                seen += 1
        self.assertEqual(seen, 2)
        bundle = json.loads((ACTION.parent / "arch-scope.json").read_text())
        self.assertTrue(bundle["in_scope"] and all(re.fullmatch(r"[a-z0-9][a-z0-9._-]*", x) for x in bundle["in_scope"]))
        self.assertNotIn("personal-memory-data", " ".join(bundle["in_scope"]))   # owner 2026-12-05: never in scope

    def test_routing_file_input_defaults_is_checked_and_reaches_only_the_review(self):
        block = input_block(self.text, "routing-file")
        self.assertIn("default: review-routing.json", block)
        self.assertNotIn("required: true", block)
        self.assertIn("BASE commit", block)
        self.assertIn('case "$IN_ROUTING_FILE" in (/*|*..*|', self.text)
        self.assertLess(self.text.index('case "$IN_ROUTING_FILE"'), self.text.index("1password/load-secrets-action"))
        steps = steps_of(self.text)
        users = [s for s in steps if "REVIEW_ROUTING_FILE: ${{ inputs.routing-file }}" in s]
        self.assertEqual(len(users), 1)
        self.assertTrue(users[0].startswith("Run the independent review"))
        self.assertIn('"REVIEW_ROUTING_FILE"', SCRIPT.read_text())
        # the old inputs stay (a caller that passes them keeps working)
        for name in ("review-order", "openai-model", "gemini-model", "op-xai-ref", "xai-model"):
            self.assertIn(f"\n  {name}:\n", self.text)

    def test_readme_documents_the_routing_file(self):
        text = README.read_text()
        for x in ("`routing-file`", "review-routing.json", '"version": 1', '"reviewer"', '"tester"', "tester_areas",
                  "tester_terse", "reviewer_context", "max_output_tokens", "BASE", "MAX_TOKENS", "exit 3"):
            self.assertIn(x, text, x)
        # owner 2026-12-11: the list is a default order; a fallback is per run and never saved
        for x in ("default order, not a state machine", "never writes the routing file", "starts again at the first "
                  "entry of each list", "never carried to a later run", "no fallback was needed", "`vendor-timeout`"):
            self.assertIn(x, text, x)

    def test_vendor_timeout_input_is_checked_and_reaches_only_the_review(self):
        block = input_block(self.text, "vendor-timeout")
        self.assertIn('default: "600"', block)
        self.assertNotIn("required: true", block)
        self.assertIn('case "$IN_VENDOR_TIMEOUT" in', self.text)
        self.assertLess(self.text.index('case "$IN_VENDOR_TIMEOUT"'), self.text.index("1password/load-secrets-action"))
        users = [s for s in steps_of(self.text) if "REVIEW_VENDOR_TIMEOUT: ${{ inputs.vendor-timeout }}" in s]
        self.assertEqual(len(users), 1)
        self.assertTrue(users[0].startswith("Run the independent review"))
        self.assertIn('"REVIEW_VENDOR_TIMEOUT"', SCRIPT.read_text())
        self.assertIn("default order, not a state", input_block(self.text, "routing-file"))

    def test_shadow_is_off_by_default_and_has_no_end_date(self):
        self.assertIn('default: "0"', input_block(self.text, "shadow"))
        self.assertNotRegex(self.text, r"\b20\d\d-\d\d-\d\d\b")
        self.assertEqual(self.text.count("inputs.shadow == '1'"), 2)

    def test_no_private_names(self):
        for path in (ACTION, README):
            text = path.read_text()
            for bad in ("/home/", "/workspace/"):
                self.assertNotIn(bad, text, f"{path.name} mentions {bad}")
            # No owner or repository slug outside placeholders: every `org/repo` must be an example.
            for m in re.finditer(r"\b([a-z0-9-]+)/([a-z0-9._-]+)@", text):
                self.assertIn(m.group(1), ("actions", "1password", "example-org", "OWNER"), m.group(0))

    def test_block_on_defaults_to_major_is_checked_and_reaches_the_script(self):
        block = input_block(self.text, "block-on")
        self.assertIn("default: major", block)
        self.assertNotIn("required: true", block)
        self.assertIn('case "$IN_BLOCK_ON" in (major|any) ;;', self.text)
        self.assertLess(self.text.index("IN_BLOCK_ON\" in"), self.text.index("1password/load-secrets-action"))
        run = [s for s in steps_of(self.text) if s.startswith("Run the independent review")]
        self.assertEqual(len(run), 1)
        self.assertIn("REVIEW_BLOCK_ON: ${{ inputs.block-on }}", run[0])

    def test_readme_documents_every_input_with_a_caller_example(self):
        text = README.read_text()
        for name in ("op-service-account-token", "op-openai-ref", "op-gemini-ref", "github-token",
                     "gov06-signoff", "builder-vendor", "review-order", "block-on", "openai-model", "gemini-model", "summary-globs",
                     "never-send-globs", "shadow", "shadow-openai-model", "shadow-gemini-model", "shadow-until",
                     "followup-on-merged", "arch-scope", "routing-file"):
            self.assertIn(f"`{name}`", text, name)
        self.assertIn("op-openai-ref: op://<vault>/<openai-item>/credential", text)
        self.assertIn("pull_request_target", text)
        self.assertIn("naming the full 40-character head sha", text)


class ParsesAsYaml(unittest.TestCase):
    def test_file_parses(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed")
        action = yaml.safe_load(ACTION.read_text())
        self.assertEqual(action["runs"]["using"], "composite")
        self.assertTrue(action["inputs"]["op-service-account-token"]["required"])
        self.assertTrue(action["inputs"]["op-openai-ref"]["required"])
        self.assertTrue(action["inputs"]["op-gemini-ref"]["required"])
        self.assertFalse(action["inputs"]["op-xai-ref"]["required"])
        self.assertEqual(action["inputs"]["op-xai-ref"]["default"], "")
        self.assertEqual(action["inputs"]["xai-model"]["default"], "")
        self.assertEqual(action["inputs"]["gov06-signoff"]["default"], "0")
        self.assertEqual(action["inputs"]["builder-vendor"]["default"], "anthropic")
        self.assertEqual(action["inputs"]["summary-globs"]["default"], "")
        self.assertEqual(action["inputs"]["never-send-globs"]["default"], "")
        self.assertEqual(action["inputs"]["shadow-until"]["default"], "")
        self.assertEqual(action["inputs"]["followup-on-merged"]["default"], "0")
        self.assertEqual(action["inputs"]["routing-file"]["default"], "review-routing.json")
        self.assertFalse(action["inputs"]["routing-file"]["required"])
        step = [s for s in action["runs"]["steps"] if s.get("name", "").startswith("Open a follow-up issue")]
        self.assertEqual(len(step), 1)
        self.assertIn("steps.review.outcome == 'failure'", step[0]["if"])
        self.assertTrue(step[0]["continue-on-error"])
        self.assertIn(".merged", step[0]["run"])


if __name__ == "__main__":
    unittest.main()
