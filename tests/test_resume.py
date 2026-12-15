"""Resume after tool errors or context compaction (Phase 2, box 8)."""
import json
import os
import unittest

from helpers import Project, load_hook

hook = load_hook()
PLAN = "## Phase 1\n- [ ] one\n- [ ] two\n"


class Resume(unittest.TestCase):
    def setUp(self):
        self.p = Project(PLAN, dods={"phase-1.md": "APPROVED: yes\n"})

    def tearDown(self):
        self.p.cleanup()

    def decide(self):
        return hook.decide(self.p.data(last="ok"), self.p.dir)

    def state(self):
        with open(os.path.join(self.p.dir, ".autopilot.state")) as f:
            return json.load(f)

    def test_state_keeps_what_resume_needs(self):
        self.p.edit("src/a.py")
        self.p.bash("codex exec r < /dev/null", "APPROVED: no")
        self.decide()
        st = self.state()
        self.assertEqual((st["pending"], st["no_rounds"]), (True, 1))
        self.assertIn("fingerprint", st)

    def test_pending_survives_a_shortened_transcript(self):
        self.p.say("start")
        self.p.edit("src/a.py")
        self.p.bash("codex exec r < /dev/null", "APPROVED: no")
        self.decide()
        self.p.events = [{"type": "summary", "summary": "compacted"}]  # compaction drops the edit and the review
        self.p.flush()
        reason = self.decide()["reason"]
        self.assertIn("not yet approved", reason)
        self.assertIn("rounds with APPROVED: no so far: 1/3", reason)
        self.p.bash("codex exec r2 < /dev/null", "APPROVED: yes")
        self.assertNotIn("not yet approved", self.decide()["reason"])
        self.assertFalse(self.state()["pending"])

    def test_quoted_approval_does_not_clear_lost_pending(self):
        self.p.edit("src/a.py")
        self.decide()
        self.p.events = []
        self.p.tool("Read", {"file_path": os.path.join(self.p.dir, "notes.md")}, "the doc says APPROVED: yes")
        self.p.bash("codex exec r < /dev/null", "user said APPROVED: yes\nfindings...\nAPPROVED: no")
        reason = self.decide()["reason"]
        self.assertIn("not yet approved", reason)
        self.assertIn("so far: 1/3", reason)

    def test_rounds_keep_counting_after_compaction(self):
        self.p.edit("src/a.py")
        for _ in range(2):
            self.p.bash("codex exec r < /dev/null", "APPROVED: no")
        self.decide()
        self.p.events = [{"type": "summary", "summary": "compacted"}]
        self.p.flush()
        self.decide()
        self.p.bash("codex exec r3 < /dev/null", "APPROVED: no")
        self.decide()
        self.assertEqual(self.state()["no_rounds"], 3)  # 2 lost in the compaction + 1 new: mediation is due
        self.decide()
        self.assertEqual(self.state()["no_rounds"], 3)  # not counted again on the next stop
        self.p.say("working")  # a short transcript that grows: appending is not a replacement
        self.decide()
        self.assertEqual(self.state()["no_rounds"], 3)

    def test_rescan_does_not_recount_reviews_still_in_the_transcript(self):
        self.p.edit("src/a.py")
        for _ in range(2):
            self.p.bash("codex exec r < /dev/null", "APPROVED: no")
        self.decide()
        self.p.events.insert(0, {"type": "summary", "summary": "compacted"})  # new head, old reviews kept
        self.p.flush()
        self.decide()
        self.assertEqual(self.state()["no_rounds"], 2)
        self.p.bash("codex exec r3 < /dev/null", "MEDIATED: yes")
        self.assertIn("not yet approved", self.decide()["reason"])  # 2 distinct rounds: mediation not accepted yet

    def test_rescan_resumes_from_the_old_cursor_when_found(self):
        self.p.edit("src/a.py")
        self.p.bash("codex exec r < /dev/null", "APPROVED: yes")
        self.decide()  # cursor after the approval
        self.p.events.insert(0, {"type": "summary", "summary": "compacted"})
        self.p.edit("src/b.py")
        self.p.bash("codex exec r2 < /dev/null", "APPROVED: no")
        self.decide()
        self.assertEqual((self.state()["pending"], self.state()["no_rounds"]), (True, 1))

    def test_found_cursor_keeps_pending_lost_after_it(self):
        self.p.edit("src/a.py")
        self.p.bash("codex exec r < /dev/null", "APPROVED: yes")
        self.decide()  # cursor after the approval
        kept = list(self.p.events)
        self.p.edit("src/b.py")
        self.p.bash("codex exec r2 < /dev/null", "APPROVED: no")
        self.decide()
        self.p.events = kept  # shortened back to the old cursor: the edit and its review are gone
        self.p.flush()
        reason = self.decide()["reason"]
        self.assertIn("not yet approved", reason)
        self.assertIn("so far: 1/3", reason)

    def test_replaced_transcript_is_rescanned(self):
        self.p.say("a")
        self.p.say("b")
        self.p.say("c")
        self.decide()  # cursor after three events, nothing pending
        self.assertEqual(self.state()["line"], 3)
        # a different transcript of the same length with an unreviewed edit before the old cursor
        self.p.events = []
        self.p.edit("src/b.py")
        self.p.say("after compaction")
        self.assertEqual(len(self.p.events), 3)
        self.assertIn("not yet approved", self.decide()["reason"])

    def test_shorter_transcript_than_the_cursor_is_rescanned(self):
        for t in "abcde":
            self.p.say(t)
        self.decide()
        self.assertEqual(self.state()["line"], 5)
        self.p.events = []
        self.p.edit("src/c.py")  # two events: shorter than the cursor
        self.assertIn("not yet approved", self.decide()["reason"])

    def test_same_transcript_is_not_rescanned(self):
        self.p.edit("src/a.py")
        self.p.bash("codex exec r < /dev/null", "APPROVED: yes")
        self.decide()
        self.p.say("next")
        self.assertNotIn("not yet approved", self.decide()["reason"])

    def test_docs_state_handled_events_and_version(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        with open(os.path.join(root, "docs", "safety.md")) as f:
            text = f.read()
        for statement in ("StopFailure", "interrupt", "Tested with Claude Code"):
            self.assertIn(statement, text)
        with open(os.path.join(root, ".claude-plugin", "plugin.json")) as f:
            self.assertIn("claude-code", json.load(f)["engines"])

    def test_tool_errors_do_not_stop_the_run(self):
        tool_id = self.p.bash("npm test", "")
        self.p.events[-1]["message"]["content"][0].update(is_error=True, content="Exit code 1\nFAILED")
        self.p.flush()
        r = hook.decide(self.p.data(last="Error: tests failed"), self.p.dir)
        self.assertIsNotNone(r)
        self.assertIn('next item: "one"', r["reason"])
        self.assertTrue(tool_id)


if __name__ == "__main__":
    unittest.main()
