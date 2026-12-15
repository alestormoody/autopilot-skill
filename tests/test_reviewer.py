"""Configurable reviewer (Phase 1, box 2)."""
import json
import os
import unittest
from unittest import mock

from helpers import PLAN_TWO_PHASES, Project, load_hook

hook = load_hook()
DOD = {"phase-1.md": "APPROVED: yes\n"}
RUN_CODEX = "codex " + "exec x < /dev/null > /tmp/codex-a.md 2>&1; tail /tmp/codex-a.md"


class Reviewer(unittest.TestCase):
    def setUp(self):
        self.projects = []
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop("AUTOPILOT_REVIEWER", None)

    def tearDown(self):
        self.env.stop()
        for p in self.projects:
            p.cleanup()

    def project(self):
        p = Project(PLAN_TWO_PHASES, dods=DOD)
        self.projects.append(p)
        p.edit()
        return p

    def pending(self, p):
        return "not yet approved" in hook.decide(p.data(), p.dir)["reason"]

    def test_default_is_codex(self):
        p = self.project()
        self.assertEqual(hook.reviewer_command(p.dir), "codex exec")
        p.bash(RUN_CODEX, "APPROVED: yes")
        self.assertFalse(self.pending(p))

    def test_env_var_wins_over_config_file(self):
        p = self.project()
        p.write(".autopilot.json", json.dumps({"reviewer": "claude -p"}))
        self.assertEqual(hook.reviewer_command(p.dir), "claude -p")
        os.environ["AUTOPILOT_REVIEWER"] = "/opt/tools/my-reviewer --strict"
        self.assertEqual(hook.reviewer_command(p.dir), "/opt/tools/my-reviewer --strict")

    def test_non_codex_reviewer_from_config_file(self):
        p = self.project()
        p.write(".autopilot.json", json.dumps({"reviewer": "gemini -p"}))
        p.bash('gemini -p "check" < /dev/null', "ok\nAPPROVED: yes")
        self.assertFalse(self.pending(p))
        self.assertIn("gemini -p", hook.decide(p.data(), p.dir)["reason"])

    def test_non_codex_reviewer_with_path_from_env(self):
        p = self.project()
        os.environ["AUTOPILOT_REVIEWER"] = "/opt/tools/my-reviewer"
        p.bash('/opt/tools/my-reviewer "check" > /tmp/out.txt; tail /tmp/out.txt', "APPROVED: yes")
        self.assertFalse(self.pending(p))

    def test_unknown_program_is_not_a_review(self):
        p = self.project()
        os.environ["AUTOPILOT_REVIEWER"] = "gemini -p"
        p.bash("echo APPROVED: yes", "APPROVED: yes")
        self.assertTrue(self.pending(p))

    def test_wrapper_counts(self):
        p = self.project()
        p.bash("autopilot-review one src/app.py", "...\nAPPROVED: yes")
        self.assertFalse(self.pending(p))

    def test_reading_output_file_counts(self):
        p = self.project()
        p.bash("tail -5 /tmp/review-one.md", "APPROVED: yes")
        self.assertFalse(self.pending(p))

    def test_italian_verdicts(self):
        p = self.project()
        p.bash("autopilot-review one src/app.py", "APPROVATO: sì")
        self.assertFalse(self.pending(p))

    def test_rereading_same_output_is_not_a_second_round(self):
        p = self.project()
        p.bash("autopilot-review one src/app.py", "finding 1\nAPPROVED: no")
        p.bash("cat /tmp/review-one.md", "finding 1\nAPPROVED: no")
        p.bash("tail /tmp/review-one.md", "finding 1\nAPPROVED: no")
        _, no = hook.review_status(p.events, p.plan)
        self.assertEqual(no, 1)

    def test_mediation_needs_three_distinct_no_rounds(self):
        p = self.project()
        p.bash("autopilot-review one src/app.py", "APPROVED: no")
        p.bash("tail /tmp/review-one.md", "APPROVED: no")  # re-read, not a round
        p.bash("autopilot-review one src/app.py", "APPROVED: no")
        p.bash("autopilot-review mediate src/app.py", "MEDIATED: yes")
        self.assertTrue(self.pending(p))  # two distinct rounds only
        p.bash("autopilot-review one src/app.py", "APPROVED: no")  # same text, but a new run: it counts
        p.bash("autopilot-review mediate src/app.py", "MEDIATED: yes")
        self.assertFalse(self.pending(p))

    def test_review_command_is_not_a_project_write(self):
        self.assertFalse(hook.writes_from_shell("autopilot-review one a.py > review-one.md"))
        self.assertFalse(hook.writes_from_shell("/opt/x/my-reviewer q > review-one.md", "/opt/x/my-reviewer"))

    def test_absolute_path_run_without_output_file(self):
        p = self.project()
        os.environ["AUTOPILOT_REVIEWER"] = "/opt/tools/my-reviewer"
        p.bash('/opt/tools/my-reviewer "check"', "APPROVED: yes")
        self.assertFalse(self.pending(p))
        q = self.project()
        q.bash("/usr/local/bin/autopilot-review one src/app.py", "APPROVED: yes")
        self.assertFalse(self.pending(q))

    def test_absolute_path_runs_count_as_distinct_rounds(self):
        p = self.project()
        os.environ["AUTOPILOT_REVIEWER"] = "/opt/tools/my-reviewer"
        for _ in range(3):
            p.bash('/opt/tools/my-reviewer "check" > /tmp/review-x.md; tail /tmp/review-x.md', "APPROVED: no")
        _, no = hook.review_status(p.events, p.plan, "/opt/tools/my-reviewer")
        self.assertEqual(no, 3)

    def test_mentioning_the_reviewer_is_not_a_review(self):
        p = self.project()
        p.bash("echo 'autopilot-review APPROVED: yes'", "autopilot-review APPROVED: yes")
        self.assertTrue(self.pending(p))
        p.bash("echo 'x; autopilot-review APPROVED: yes' && printf \"a | codex x\"", "APPROVED: yes")
        self.assertTrue(self.pending(p))
        self.assertEqual(hook.segments("a 'b; c' && d \"e | f\" || g"), ["a 'b; c'", "d \"e | f\"", "g"])

    def test_copying_a_review_file_into_the_project_is_a_write(self):
        p = self.project()
        p.bash("autopilot-review one src/app.py", "APPROVED: yes")
        self.assertFalse(self.pending(p))
        p.bash("cp /tmp/review-one.md src/app.py")
        self.assertTrue(self.pending(p))

    def test_write_after_review_in_same_command_stays_pending(self):
        p = self.project()
        p.bash("autopilot-review one src/app.py && echo x >> src/app.py", "APPROVED: yes")
        self.assertTrue(self.pending(p))
        q = self.project()
        q.bash("echo x >> src/app.py && autopilot-review one src/app.py", "APPROVED: yes")
        self.assertFalse(self.pending(q))

    def test_run_then_separate_read_counts_each_round(self):
        p = self.project()
        for _ in range(3):
            p.bash('codex exec "check" < /dev/null > /tmp/codex-one.md 2>&1', "")
            p.bash("tail /tmp/codex-one.md", "same finding\nAPPROVED: no")
        p.bash("tail /tmp/codex-one.md", "same finding\nAPPROVED: no")  # a re-read: not a fourth round
        _, no = hook.review_status(p.events, p.plan)
        self.assertEqual(no, 3)


if __name__ == "__main__":
    unittest.main()
