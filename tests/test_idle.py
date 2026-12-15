"""No silent stops (Phase 2, box 7)."""
import os
import unittest

from helpers import Project, load_hook

hook = load_hook()
PLAN = "## Phase 1\n- [ ] stuck box\n- [ ] next box\n"


class Idle(unittest.TestCase):
    def setUp(self):
        self.p = Project(PLAN, dods={"phase-1.md": "APPROVED: yes\n"})

    def tearDown(self):
        self.p.cleanup()
        os.environ.pop("AUTOPILOT_MAX_IDLE", None)

    def decide(self, last="still working"):
        return hook.decide(self.p.data(last=last), self.p.dir)

    def test_idle_asks_for_a_blocker_then_moves_on(self):
        for _ in range(hook.NO_PROGRESS):
            self.decide()
        reason = self.decide()["reason"]
        self.assertIn("record it in .planning/decisions.md as `BLOCKED:", reason)
        self.p.write(".planning/decisions.md", "- BLOCKED: stuck box — needs an API key\n")
        reason = self.decide()["reason"]  # recording the blocker is progress
        self.assertIn('next item: "next box"', reason)
        self.assertNotIn("No progress", reason)

    def test_cap_requires_the_summary_before_stopping(self):
        self.p.write(".planning/decisions.md", "- BLOCKED: stuck box — needs an API key\n")
        results = [self.decide() for _ in range(hook.MAX_IDLE + 1)]
        self.assertTrue(all(r is not None for r in results))
        self.assertIn("then write the final summary", results[-1]["reason"])
        self.assertIsNotNone(self.decide(last="BLOCKED: something else"))  # does not name the recorded blocker
        self.assertIsNone(self.decide(last="Summary\nBLOCKED: stuck box (API key)"))
        self.assertTrue(self.p.exists(".autopilot"))

    def test_cap_is_configurable(self):
        os.environ["AUTOPILOT_MAX_IDLE"] = "3"
        results = [self.decide() for _ in range(4)]
        self.assertIn("3 stops in a row without progress", results[3]["reason"])

    def test_safety_doc_states_the_claude_code_limit(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "docs", "safety.md")) as f:
            text = f.read()
        self.assertIn("8 Stop-hook continuations", text)
        self.assertIn("AUTOPILOT_MAX_IDLE", text)

    def test_cap_stays_below_claude_code_limit(self):
        os.environ["AUTOPILOT_MAX_IDLE"] = "50"
        self.assertEqual(hook.max_idle(), 7)
        os.environ["AUTOPILOT_MAX_IDLE"] = "0"
        self.assertEqual(hook.max_idle(), 1)

    def test_repeated_no_without_pending_changes_is_progress(self):
        """DoD reviews: nothing pending, the same `APPROVED: no` each round still counts as progress."""
        self.decide()
        for _ in range(hook.MAX_IDLE + 2):
            self.p.bash("codex exec dod < /dev/null", "1. criterion 2 is vague\nAPPROVED: no")
            reason = self.decide()["reason"]
            self.assertNotIn("No progress", reason)
            self.assertIn("without progress 0/", reason)

    def test_review_round_is_progress(self):
        self.p.edit("src/a.py")
        for verdict in ("APPROVED: no", "APPROVED: no", "APPROVED: no"):
            self.p.bash("codex exec r < /dev/null", verdict)
            self.assertNotIn("No progress", self.decide()["reason"])


if __name__ == "__main__":
    unittest.main()
