import os, sys, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.privacy_gate import evaluate, builder_of

HEAD = "a" * 40
OLD = "b" * 40
BODY = "Some change.\n\nBuilder-agent: builder-1\n"


def c(agent, sha, verdict, t, cid=1, edited=None, extra=""):
    return {"id": cid, "created_at": t, "updated_at": edited or t,
            "body": f"Review notes.\nPrivacy-reviewed-by-agent: {agent} @ {sha}\nPrivacy-verdict: {verdict}\n{extra}"}


def raw(body, t="t1", cid=1):
    return {"id": cid, "created_at": t, "updated_at": t, "body": body}


APPROVE1 = c("reviewer-1", HEAD, "APPROVE", "t1", 1)


class PrivacyGateBasics(unittest.TestCase):
    def test_approve_from_other_agent_passes(self):
        self.assertTrue(evaluate(BODY, [APPROVE1], HEAD)[0])

    def test_no_comments_fails_closed(self):
        self.assertFalse(evaluate(BODY, [], HEAD)[0])

    def test_missing_builder_line_fails(self):
        self.assertFalse(evaluate("no builder", [APPROVE1], HEAD)[0])

    def test_two_builder_lines_fail(self):
        self.assertFalse(evaluate(BODY + "Builder-agent: someone-else\n", [APPROVE1], HEAD)[0])

    def test_builder_self_approval_does_not_count(self):
        self.assertFalse(evaluate(BODY, [c("builder-1", HEAD, "APPROVE", "t1")], HEAD)[0])

    def test_approval_for_old_head_ignored(self):
        self.assertFalse(evaluate(BODY, [c("reviewer-1", OLD, "APPROVE", "t1")], HEAD)[0])

    def test_short_sha_does_not_approve(self):
        self.assertFalse(evaluate(BODY, [c("reviewer-1", HEAD[:12], "APPROVE", "t1")], HEAD)[0])

    def test_invalid_head_fails(self):
        self.assertFalse(evaluate(BODY, [APPROVE1], "not-a-sha")[0])

    def test_uppercase_sha_and_lowercase_verdict(self):
        self.assertTrue(evaluate(BODY, [c("reviewer-1", HEAD.upper(), "approve", "t1")], HEAD)[0])

    def test_markdown_emphasis_allowed_on_approve(self):
        body = f"**Privacy-reviewed-by-agent:** reviewer-1 @ {HEAD}\n**Privacy-verdict:** **APPROVE**\n"
        self.assertTrue(evaluate(BODY, [raw(body)], HEAD)[0])

    def test_builder_of(self):
        self.assertEqual(builder_of(BODY), "builder-1")
        self.assertIsNone(builder_of(""))
        self.assertIsNone(builder_of("Builder-agent: two words\n"))


class PrivacyGateOrdering(unittest.TestCase):
    def test_latest_by_creation_wins(self):
        comments = [c("reviewer-1", HEAD, "APPROVE", "2026-01-01T00:00:00Z", 1),
                    c("reviewer-1", HEAD, "CHANGES REQUESTED", "2026-01-02T00:00:00Z", 2)]
        self.assertFalse(evaluate(BODY, comments, HEAD)[0])
        comments.append(c("reviewer-1", HEAD, "APPROVE", "2026-01-03T00:00:00Z", 3))
        self.assertTrue(evaluate(BODY, comments, HEAD)[0])

    def test_edited_old_approve_cannot_beat_later_block(self):
        # bypass: an old APPROVE edited after a later block used to win on updated_at
        comments = [c("reviewer-1", HEAD, "APPROVE", "2026-01-01T00:00:00Z", 1, edited="2026-01-05T00:00:00Z"),
                    c("reviewer-1", HEAD, "REQUEST-CHANGES", "2026-01-02T00:00:00Z", 2)]
        self.assertFalse(evaluate(BODY, comments, HEAD)[0])

    def test_edited_comment_counts_as_blocking(self):
        self.assertFalse(evaluate(BODY, [c("reviewer-1", HEAD, "APPROVE", "t1", 1, edited="t2")], HEAD)[0])

    def test_agent_ids_compared_case_insensitively(self):
        # bypass: "Reviewer-1" blocking used to be a different agent from "reviewer-1"
        comments = [c("reviewer-1", HEAD, "APPROVE", "t1", 1), c("Reviewer-1", HEAD, "REQUEST-CHANGES", "t2", 2)]
        self.assertFalse(evaluate(BODY, comments, HEAD)[0])
        self.assertFalse(evaluate("Builder-agent: REVIEWER-1\n", [APPROVE1], HEAD)[0])


class PrivacyGateBlocking(unittest.TestCase):
    def test_any_other_agent_blocking_fails(self):
        self.assertFalse(evaluate(BODY, [APPROVE1, c("reviewer-2", HEAD, "CHANGES REQUESTED", "t1", 2)], HEAD)[0])

    def test_builder_blocking_verdict_blocks(self):
        self.assertFalse(evaluate(BODY, [APPROVE1, c("builder-1", HEAD, "CHANGES REQUESTED", "t1", 2)], HEAD)[0])

    def test_renaming_builder_cannot_silence_a_blocking_reviewer(self):
        comments = [APPROVE1, c("reviewer-2", HEAD, "CHANGES REQUESTED", "t1", 2)]
        self.assertFalse(evaluate("Builder-agent: reviewer-2\n", comments, HEAD)[0])

    def test_sloppy_blocking_verdicts_still_block(self):
        # bypass: verdicts not formatted exactly used to be skipped silently
        for verdict in ["REQUEST-CHANGES.", "Request changes (see notes)", "**CHANGES REQUESTED**",
                        "APPROVE.", "APPROVE (with notes)", "approve, but", ""]:
            with self.subTest(verdict=verdict):
                self.assertFalse(evaluate(BODY, [APPROVE1, c("reviewer-2", HEAD, verdict, "t2", 2)], HEAD)[0])

    def test_sloppy_review_line_naming_head_blocks(self):
        for line in [f"reviewer-2 @ {HEAD} (head)", f"reviewer-2 {HEAD}", f"reviewer-2 @ `{HEAD}`."]:
            with self.subTest(line=line):
                body = f"Privacy-reviewed-by-agent: {line}\nPrivacy-verdict: REQUEST-CHANGES\n"
                self.assertFalse(evaluate(BODY, [APPROVE1, raw(body, "t2", 2)], HEAD)[0])

    def test_missing_verdict_line_naming_head_blocks(self):
        body = f"Privacy-reviewed-by-agent: reviewer-2 @ {HEAD}\nStill looking.\n"
        self.assertFalse(evaluate(BODY, [APPROVE1, raw(body, "t2", 2)], HEAD)[0])

    def test_two_verdict_lines_block(self):
        body = f"Privacy-reviewed-by-agent: reviewer-2 @ {HEAD}\nPrivacy-verdict: APPROVE\nPrivacy-verdict: REQUEST-CHANGES\n"
        self.assertFalse(evaluate(BODY, [APPROVE1, raw(body, "t2", 2)], HEAD)[0])


class PrivacyGateQuotedText(unittest.TestCase):
    def test_fenced_signoff_does_not_count(self):
        body = f"Example:\n```\nPrivacy-reviewed-by-agent: reviewer-1 @ {HEAD}\nPrivacy-verdict: APPROVE\n```\n"
        self.assertFalse(evaluate(BODY, [raw(body)], HEAD)[0])

    def test_quoted_signoff_does_not_count(self):
        body = f"> Privacy-reviewed-by-agent: reviewer-1 @ {HEAD}\n> Privacy-verdict: APPROVE\n"
        self.assertFalse(evaluate(BODY, [raw(body)], HEAD)[0])

    def test_fenced_builder_line_does_not_count(self):
        self.assertIsNone(builder_of("```\nBuilder-agent: builder-1\n```\n"))


def block_with(review_line, verdict_line="Privacy-verdict: REQUEST-CHANGES"):
    return raw(f"{review_line}\n{verdict_line}\n", "t2", 2)


class PrivacyGateDecoratedBlocks(unittest.TestCase):
    """Second-review bypasses: a decorated blocking verdict must still block an earlier APPROVE."""

    def assertBlocks(self, comment):
        self.assertFalse(evaluate(BODY, [APPROVE1, comment], HEAD)[0])

    def test_list_heading_and_table_markers(self):
        for prefix in ["- ", "* ", "1. ", "2) ", "## ", "| "]:
            with self.subTest(prefix=prefix):
                self.assertBlocks(block_with(f"{prefix}Privacy-reviewed-by-agent: reviewer-2 @ {HEAD}",
                                             f"{prefix}Privacy-verdict: REQUEST-CHANGES"))

    def test_field_name_variants(self):
        for name in ["Privacy reviewed by agent", "Privacy\u2011reviewed\u2011by\u2011agent",
                     "Privacy-\u200breviewed-by-agent", "\ufeffPrivacy-reviewed-by-agent", "Reviewed-by-agent"]:
            with self.subTest(name=name):
                self.assertBlocks(block_with(f"{name}: reviewer-2 @ {HEAD}"))

    def test_fullwidth_colon_and_hub_format(self):
        self.assertBlocks(block_with(f"Privacy-reviewed-by-agent\uff1a reviewer-2 @ {HEAD}"))
        self.assertBlocks(block_with(f"Reviewed-by-agent: reviewer-2 @ {HEAD}", "Review-verdict: REQUEST-CHANGES"))

    def test_short_or_broken_sha_still_blocks(self):
        self.assertBlocks(block_with(f"Privacy-reviewed-by-agent: reviewer-2 @ {HEAD[:7]}"))
        broken = HEAD[:20] + "\u200b" + HEAD[20:]
        self.assertBlocks(block_with(f"Privacy-reviewed-by-agent: reviewer-2 @ {broken}"))

    def test_verdict_without_review_line_but_naming_head_blocks(self):
        self.assertBlocks(raw(f"Head {HEAD[:10]}.\nPrivacy-verdict: REQUEST-CHANGES\n", "t2", 2))

    def test_inline_triple_backtick_does_not_hide_later_lines(self):
        self.assertBlocks(raw(f"```inline``` text\nPrivacy-reviewed-by-agent: reviewer-2 @ {HEAD}\n"
                              f"Privacy-verdict: REQUEST-CHANGES\n", "t2", 2))

    def test_unrelated_comment_mentioning_head_does_not_block(self):
        comments = [APPROVE1, raw(f"Pushed {HEAD}; please review.", "t2", 2)]
        self.assertTrue(evaluate(BODY, comments, HEAD)[0])


class PrivacyGateWrappedBlocks(unittest.TestCase):
    """Third-review bypass: a blocking verdict wrapped so it does not render must still block."""

    def test_wrapped_blocking_verdicts_block(self):
        lines = f"Privacy-reviewed-by-agent: reviewer-2 @ {HEAD}\nPrivacy-verdict: REQUEST-CHANGES\n"
        quoted = "".join("> " + l + "\n" for l in lines.splitlines())
        for body in ["```\n" + lines + "```\n", "~~~\n" + lines + "~~~\n", quoted, "<!--\n" + lines + "-->\n",
                     "    " + lines.replace("\n", "\n    ")]:
            with self.subTest(body=body[:12]):
                self.assertFalse(evaluate(BODY, [APPROVE1, raw(body, "t2", 2)], HEAD)[0])

    def test_any_html_comment_marker_hides_later_approvals(self):
        # fail closed for approvals: GitHub can hide text after a mid-line `<!--`, so the gate does too
        body = f"About the `<!--` marker.\nPrivacy-reviewed-by-agent: reviewer-1 @ {HEAD}\nPrivacy-verdict: APPROVE\n"
        self.assertFalse(evaluate(BODY, [raw(body)], HEAD)[0])
        closed = f"Note <!-- hidden --> shown.\nPrivacy-reviewed-by-agent: reviewer-1 @ {HEAD}\nPrivacy-verdict: APPROVE\n"
        self.assertTrue(evaluate(BODY, [raw(closed)], HEAD)[0])

    def test_dash_or_equals_separator_blocks(self):
        for sep in [" \u2014 ", " = ", " \u2013 "]:
            with self.subTest(sep=sep):
                body = f"Privacy-reviewed-by-agent{sep}reviewer-2 @ {HEAD}\nPrivacy-verdict{sep}REQUEST-CHANGES\n"
                self.assertFalse(evaluate(BODY, [APPROVE1, raw(body, "t2", 2)], HEAD)[0])


class PrivacyGateTwoAgentsOneComment(unittest.TestCase):
    def test_block_counts_for_every_agent_named(self):
        both = raw(f"Privacy-reviewed-by-agent: reviewer-1 @ {HEAD}\nPrivacy-reviewed-by-agent: reviewer-2 @ {HEAD}\n"
                   f"Privacy-verdict: REQUEST-CHANGES\n", "t1", 1)
        later = c("reviewer-1", HEAD, "APPROVE", "t2", 2)
        self.assertFalse(evaluate(BODY, [both, later], HEAD)[0])


class PrivacyGateOtherSignoffs(unittest.TestCase):
    """Hub re-review: a code-review sign-off that approves must not block the privacy gate."""

    def test_code_review_approve_alongside_privacy_approve_passes(self):
        code = raw(f"Reviewed-by-agent: code-reviewer-1 @ {HEAD}\nReview-verdict: APPROVE\n", "t2", 2)
        self.assertTrue(evaluate(BODY, [APPROVE1, code], HEAD)[0])
        both = raw(f"Privacy-reviewed-by-agent: reviewer-1 @ {HEAD}\nPrivacy-verdict: APPROVE\n\n"
                   f"Reviewed-by-agent: reviewer-1 @ {HEAD}\nReview-verdict: APPROVE\n")
        self.assertTrue(evaluate(BODY, [both], HEAD)[0])

    def test_code_review_approve_alone_does_not_pass(self):
        code = raw(f"Reviewed-by-agent: code-reviewer-1 @ {HEAD}\nReview-verdict: APPROVE\n")
        self.assertFalse(evaluate(BODY, [code], HEAD)[0])

    def test_code_review_block_blocks(self):
        for verdict in ["REQUEST-CHANGES", "APPROVE.", "\u0410PPROVE"]:
            with self.subTest(verdict=verdict):
                code = raw(f"Reviewed-by-agent: code-reviewer-1 @ {HEAD}\nReview-verdict: {verdict}\n", "t2", 2)
                self.assertFalse(evaluate(BODY, [APPROVE1, code], HEAD)[0])


class PrivacyGateHiddenApprovals(unittest.TestCase):
    def test_quote_inside_list_item_does_not_approve(self):
        body = f"- > Privacy-reviewed-by-agent: reviewer-1 @ {HEAD}\n- > Privacy-verdict: APPROVE\n"
        self.assertFalse(evaluate(BODY, [raw(body)], HEAD)[0])

    def test_mid_line_html_comment_approve_does_not_count(self):
        body = f"Done <!--\nPrivacy-reviewed-by-agent: reviewer-1 @ {HEAD}\nPrivacy-verdict: APPROVE\n-->\n"
        self.assertFalse(evaluate(BODY, [raw(body)], HEAD)[0])

    def test_html_comment_approve_does_not_count(self):
        body = f"<!--\nPrivacy-reviewed-by-agent: reviewer-1 @ {HEAD}\nPrivacy-verdict: APPROVE\n-->\n"
        self.assertFalse(evaluate(BODY, [raw(body)], HEAD)[0])

    def test_indented_code_approve_does_not_count(self):
        body = f"    Privacy-reviewed-by-agent: reviewer-1 @ {HEAD}\n    Privacy-verdict: APPROVE\n"
        self.assertFalse(evaluate(BODY, [raw(body)], HEAD)[0])

    def test_unicode_line_separator_is_not_a_line_break(self):
        body = f"Privacy-reviewed-by-agent: reviewer-1 @ {HEAD}\u2028Privacy-verdict: APPROVE\n"
        self.assertFalse(evaluate(BODY, [raw(body)], HEAD)[0])


class PrivacyGateAgentIds(unittest.TestCase):
    def test_zero_width_in_builder_id_is_the_same_agent(self):
        comments = [c("builder-1\u200b", HEAD, "APPROVE", "t1")]
        self.assertFalse(evaluate(BODY, comments, HEAD)[0])

    def test_invalid_id_characters_cannot_approve(self):
        self.assertFalse(evaluate(BODY, [c("reviewer/1", HEAD, "APPROVE", "t1")], HEAD)[0])
        self.assertIsNone(builder_of("Builder-agent: builder 1\n"))


class PrivacyGatePerformance(unittest.TestCase):
    def test_old_backtracking_shape_is_fast(self):
        # the shape that took about 21 s at three thousand spaces on the regex parser of commit f3fa678
        body = "Privacy-verdict:" + " " * 3000 + "x " * 10 + "!\n"
        start = time.time()
        evaluate(BODY, [raw(body + f"Privacy-reviewed-by-agent: r @ {HEAD}\n")] * 20, HEAD)
        self.assertLess(time.time() - start, 2.0)

    def test_many_markers_is_fast(self):
        body = ("#" * 65000 + "\n") + ("- " * 32000 + "\n")
        start = time.time()
        evaluate(BODY, [raw(body, "t1", i) for i in range(100)], HEAD)
        self.assertLess(time.time() - start, 10.0)

    def test_long_whitespace_is_linear(self):
        # bypass: a backtracking pattern took about 90 s on 4,000 spaces
        body = "Privacy-reviewed-by-agent:" + " " * 200000 + "x\n" + "Privacy-verdict:" + " " * 200000 + "\n"
        start = time.time()
        evaluate("Builder-agent:" + " " * 200000 + "b\n", [raw(body)] * 5, HEAD)
        self.assertLess(time.time() - start, 2.0)


if __name__ == "__main__":
    unittest.main()


class PrivacyGateMainFailsClosed(unittest.TestCase):
    """main(): pending before the PR fetch, failure on any later error."""

    def run_main(self, event, fail_fetch):
        import json, tempfile
        import tools.privacy_gate as g
        calls = []

        def fake_api(url, token, data=None, tries=3):
            calls.append((url, data))
            if data is None and "/pulls/" in url:
                if fail_fetch:
                    raise OSError("network")
                return {"head": {"sha": HEAD}, "body": BODY}, ""
            if data is None:
                return [], ""
            return None, ""

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(event, f)
        env = {"GITHUB_TOKEN": "x", "GITHUB_REPOSITORY": "o/r", "GITHUB_EVENT_PATH": f.name}
        old_api, old_env = g._api, {k: os.environ.get(k) for k in list(env) + ["PR_NUMBER"]}
        try:
            g._api = fake_api
            os.environ.update(env)
            os.environ.pop("PR_NUMBER", None)
            rc = g.main()
        finally:
            g._api = old_api
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            os.unlink(f.name)
        return rc, calls

    def test_pending_is_set_before_the_fetch_and_failure_after_an_error(self):
        rc, calls = self.run_main({"pull_request": {"number": 7, "head": {"sha": HEAD}}}, fail_fetch=True)
        self.assertEqual(rc, 1)
        self.assertEqual(calls[0][1]["state"], "pending")
        self.assertIn("/pulls/7", calls[1][0])
        self.assertEqual(calls[-1][1]["state"], "failure")

    def test_comment_event_with_failed_fetch_exits_non_zero(self):
        rc, calls = self.run_main({"issue": {"number": 7, "pull_request": {}}}, fail_fetch=True)
        self.assertEqual(rc, 1)
        self.assertFalse([c for c in calls if c[1] is not None])

    def test_pr_event_without_token_fails_closed(self):
        import json, tempfile
        import tools.privacy_gate as g
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"pull_request": {"number": 7, "head": {"sha": HEAD}}}, f)
        saved = {k: os.environ.get(k) for k in ("GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_EVENT_PATH", "PR_NUMBER")}
        try:
            for k in saved:
                os.environ.pop(k, None)
            os.environ["GITHUB_EVENT_PATH"] = f.name
            self.assertEqual(g.main(), 1)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            os.unlink(f.name)

    def test_no_verdict_sets_failure(self):
        rc, calls = self.run_main({"pull_request": {"number": 7, "head": {"sha": HEAD}}}, fail_fetch=False)
        self.assertEqual(rc, 1)
        self.assertEqual(calls[-1][1]["state"], "failure")


class PrivacyGateSeparatorsInNames(unittest.TestCase):
    """Follow-up: dashes or `=` used in place of the hyphens inside the field names still block."""

    def test_dash_or_equals_in_names_and_separator_blocks(self):
        for sep in ["\u2013", "\u2014", "="]:
            with self.subTest(sep=sep):
                body = (f"Privacy{sep}reviewed{sep}by{sep}agent{sep} reviewer-2 @ {HEAD}\n"
                        f"Privacy{sep}verdict{sep} REQUEST-CHANGES\n")
                self.assertFalse(evaluate(BODY, [APPROVE1, raw(body, "t2", 2)], HEAD)[0])


class PrivacyGateParkedGaps(unittest.TestCase):
    """Parked gaps: a blocking field after the 60th character, and a spaced hyphen as the separator."""

    def test_field_after_sixty_characters_blocks(self):
        prefix = "Notes on this pass, written before the verdict line itself, as plain words "
        self.assertGreater(len(prefix), 60)
        body = f"{prefix}Privacy-reviewed-by-agent: reviewer-2 @ {HEAD}\n{prefix}Privacy-verdict: REQUEST-CHANGES\n"
        self.assertFalse(evaluate(BODY, [APPROVE1, raw(body, "t2", 2)], HEAD)[0])

    def test_spaced_hyphen_separator_blocks(self):
        body = f"Privacy-reviewed-by-agent - reviewer-2 @ {HEAD}\nPrivacy-verdict - REQUEST-CHANGES\n"
        self.assertFalse(evaluate(BODY, [APPROVE1, raw(body, "t2", 2)], HEAD)[0])

    def test_hyphens_inside_names_are_not_separators(self):
        self.assertTrue(evaluate(BODY, [APPROVE1], HEAD)[0])

    def test_long_separator_lines_stay_fast(self):
        body = ("a - " * 200000) + "\n" + (":" * 400000) + "\n"
        start = time.time()
        evaluate(BODY, [raw(body + f"x {HEAD}\n", "t1", i) for i in range(5)], HEAD)
        self.assertLess(time.time() - start, 10.0)


class PrivacyGateReviewerLogins(unittest.TestCase):
    """Issue 29: with an allowlist, only listed GitHub authors can approve."""

    def with_login(self, comment, login):
        comment = dict(comment)
        comment["user"] = {"login": login}
        return comment

    def test_allowlisted_author_approves(self):
        ok, _ = evaluate(BODY, [self.with_login(APPROVE1, "reviewer-bot")], HEAD, {"Reviewer-Bot"})
        self.assertTrue(ok)

    def test_builder_account_cannot_approve_under_a_made_up_id(self):
        ok, _ = evaluate(BODY, [self.with_login(APPROVE1, "owner-account")], HEAD, {"reviewer-bot"})
        self.assertFalse(ok)

    def test_block_from_any_author_still_blocks(self):
        block = self.with_login(c("reviewer-2", HEAD, "REQUEST-CHANGES", "t2", 2), "owner-account")
        ok, _ = evaluate(BODY, [self.with_login(APPROVE1, "reviewer-bot"), block], HEAD, {"reviewer-bot"})
        self.assertFalse(ok)

    def test_no_allowlist_keeps_old_behaviour_and_says_so(self):
        ok, reason = evaluate(BODY, [APPROVE1], HEAD)
        self.assertTrue(ok)
        self.assertIn("not checked", reason)

    def test_load_reviewer_logins(self):
        import tempfile
        from tools.privacy_gate import load_reviewer_logins
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(load_reviewer_logins(d), set())
            os.makedirs(os.path.join(d, ".github"))
            with open(os.path.join(d, ".github", "privacy-reviewers.txt"), "w") as f:
                f.write("# reviewers\nreviewer-bot  # the reviewer identity\n\n")
            self.assertEqual(load_reviewer_logins(d), {"reviewer-bot"})
