"""Non-blocking blockers (Phase 2, box 2)."""
import unittest

from helpers import Project, load_hook

hook = load_hook()
OK = "APPROVED: yes\n"
PLAN = """# Plan

## Phase 1
- [x] setup
- [ ] payments with the provider
- [ ] invoices (after: payments)
- [ ] reports (after: invoices)
- [ ] logging

## Phase 2
- [ ] export (after: phase 1)
- [ ] docs
"""


class Blockers(unittest.TestCase):
    def setUp(self):
        self.p = Project(PLAN, dods={"phase-1.md": OK, "phase-2.md": OK})

    def tearDown(self):
        self.p.cleanup()

    def decide(self, last="ok"):
        if self.p.exists(".autopilot.state"):  # each call stands alone: the idle counter is tested elsewhere
            import os
            os.remove(os.path.join(self.p.dir, ".autopilot.state"))
        return hook.decide(self.p.data(last=last), self.p.dir)

    def block(self, *items):
        self.p.write(".planning/decisions.md", "# Decisions\n\n" + "".join(
            f"- BLOCKED: {i} — needs the owner's choice\n" for i in items))

    def test_parse_blockers(self):
        text = "- BLOCKED: payments — which provider?\nBLOCCATO: logging -- quale servizio\nBLOCKED: no reason\n"
        self.assertEqual(hook.blockers(text), ["payments", "logging"])

    def test_skips_blocked_box_and_its_dependants(self):
        self.block("payments")
        reason = self.decide()["reason"]
        self.assertIn('next item: "logging"', reason)

    def test_transitive_dependency(self):
        phases = hook.plan_phases(PLAN)
        ready = {box for _, box in hook.available(phases, ["payments"])}
        self.assertNotIn("invoices (after: payments)", ready)
        self.assertNotIn("reports (after: invoices)", ready)
        self.assertNotIn("export (after: phase 1)", ready)
        self.assertEqual(ready, {"logging", "docs"})

    def test_after_waits_for_an_open_box_even_unblocked(self):
        ready = {box for _, box in hook.available(hook.plan_phases(PLAN), [])}
        self.assertIn("payments with the provider", ready)
        self.assertNotIn("invoices (after: payments)", ready)

    def test_moves_to_a_later_phase(self):
        self.block("payments", "logging")
        reason = self.decide()["reason"]
        self.assertIn('phase 2, next item: "docs"', reason)
        self.assertNotIn("VERIFIED", reason)

    def test_later_phase_still_needs_its_dod(self):
        self.p.write(".planning/dod/phase-2.md", "draft\n")
        self.block("payments", "logging")
        self.assertIn("phase 2: before development the Definition of Done", self.decide()["reason"])

    def test_blocked_phase_stays_incomplete(self):
        self.p.write(".planning/PLAN.md", "## Phase 1\n- [x] a\n- [ ] b\n\n## Phase 2\n- [x] c\n")
        self.p.write(".planning/dod/phase-2.md", OK + "VERIFIED: yes\n")
        self.block("b")
        reason = self.decide()["reason"]
        self.assertIn("no independent box is left", reason)
        self.assertTrue(self.p.exists(".autopilot"))

    def test_final_summary_requested_then_accepted(self):
        self.block("payments", "logging", "docs")
        self.assertIn("Write the final summary", self.decide(last="I am done for now.")["reason"])
        self.assertIn("Write the final summary", self.decide(last="BLOCKED: payments — provider")["reason"])
        self.assertIn("Write the final summary", self.decide(last="I looked at payments, logging, docs.\nfailed: x")["reason"])
        self.assertIn("Write the final summary",
                      self.decide(last="payments logging docs\nneeds input: which provider?")["reason"])
        last = "Summary.\nBLOCKED: payments (provider), logging (service), docs (tone)"
        self.assertIsNone(self.decide(last=last))
        self.assertTrue(self.p.exists(".autopilot"))  # the run can be resumed once the owner decides

    def test_stop_line_with_independent_work_left(self):
        self.block("payments")
        reason = self.decide(last="needs input: which provider?")["reason"]
        self.assertIn("independent work is left", reason)
        self.assertIn('next item: "logging"', reason)

    def test_recording_a_blocker_is_not_work_to_review(self):
        self.p.tool("Write", {"file_path": self.p.dir + "/.planning/decisions.md"}, "ok")
        self.p.bash("echo '- BLOCKED: logging — x' >> .planning/decisions.md", "")
        self.p.bash("printf 'decided\\n' >> assumptions.md", "")
        self.p.bash("echo y >> .planning/decisions.md 2>/dev/null", "")
        self.assertEqual(hook.review_status(self.p.events, self.p.plan), (False, 0))
        self.p.bash("echo x >> src/app.py", "")
        self.assertEqual(hook.review_status(self.p.events, self.p.plan), (True, 0))
        for mixed in ("git restore -- src/app.py .planning/decisions.md", "cp src/a.py .planning/decisions.md",
                      "sed -i s/a/b/ src/app.py > .planning/decisions.md", "rm src/app.py .planning/assumptions.md",
                      "echo x > src/app.py > .planning/decisions.md", "echo x 1>src/app.py > .planning/decisions.md",
                      "echo x 2>>src/log.txt >> .planning/decisions.md", "echo x &>src/app.py >> assumptions.md",
                      "echo x >.planning/decisions.md>src/app.py"):
            self.assertFalse(hook.bookkeeping(mixed), mixed)
            p = Project(PLAN)
            try:
                p.bash(mixed, "")
                self.assertEqual(hook.review_status(p.events, p.plan)[0], True, mixed)
            finally:
                p.cleanup()

    def test_reason_forbids_questions_after_start(self):
        reason = self.decide()["reason"]
        self.assertIn("Do not ask the user questions", reason)
        self.assertIn(".planning/assumptions.md", reason)

    def test_unblocking_resumes_the_box(self):
        self.block("payments")
        self.p.write(".planning/decisions.md", "# Decisions\n\n- payments: provider chosen, unblocked\n")
        self.assertIn('next item: "payments with the provider"', self.decide()["reason"])


if __name__ == "__main__":
    unittest.main()
