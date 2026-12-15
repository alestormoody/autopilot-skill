"""Behaviour parity with the private version (Phase 1, box 1)."""
import os
import unittest

from helpers import PLAN_TWO_PHASES, Project, load_hook

hook = load_hook()


class Parity(unittest.TestCase):
    def setUp(self):
        self.projects = []

    def tearDown(self):
        for p in self.projects:
            p.cleanup()

    def project(self, *a, **k):
        p = Project(*a, **k)
        self.projects.append(p)
        return p

    def decide(self, p, **k):
        return hook.decide(p.data(**k), p.dir)

    def test_no_marker_lets_it_stop(self):
        p = self.project(PLAN_TWO_PHASES, marker=None)
        self.assertIsNone(self.decide(p))

    def test_never_reads_private_marker(self):
        p = self.project(PLAN_TWO_PHASES, marker=".autopilota")
        self.assertIsNone(self.decide(p))
        self.assertFalse(p.exists(".autopilot.state"))
        self.assertFalse(p.exists(".autopilota.stato"))

    def test_asks_for_dod_first(self):
        p = self.project(PLAN_TWO_PHASES)
        r = self.decide(p)
        self.assertEqual(r["decision"], "block")
        self.assertIn("phase 1", r["reason"])
        self.assertIn("phase-1.md", r["reason"])
        self.assertTrue(p.exists(".autopilot.state"))

    def test_dod_markers_english_and_italian(self):
        for line in ("APPROVED: yes", "MEDIATED: yes", "APPROVATO: sì", "MEDIATO: si"):
            p = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": f"criteria\n{line}\n"})
            r = self.decide(p)
            self.assertIn('next item: "one"', r["reason"], line)

    def test_phase_close_needs_verified(self):
        plan = PLAN_TWO_PHASES.replace("- [ ] one", "- [x] one").replace("- [ ] two", "- [x] two")
        p = self.project(plan, dods={"phase-1.md": "APPROVED: yes\n"})
        self.assertIn("final check is missing", self.decide(p)["reason"])
        for line in ("VERIFIED: yes", "VERIFICATA: sì"):
            p = self.project(plan, dods={"phase-1.md": f"APPROVED: yes\n{line}\n"})
            self.assertIn("phase 2", self.decide(p)["reason"], line)

    def test_plan_without_phases_is_single(self):
        p = self.project("# Plan\n- [ ] a\n- [ ] b\n")
        self.assertIn("phase-single.md", self.decide(p)["reason"])
        p = self.project("# Plan\n- [ ] a\n", dods={"phase-single.md": "APPROVED: yes\n"})
        self.assertIn('next item: "a"', self.decide(p)["reason"])

    def test_italian_phase_headings(self):
        p = self.project("## Fase 1\n- [ ] uno\n")
        self.assertIn("phase-1.md", self.decide(p)["reason"])

    def test_stop_lines(self):
        """Phase 2: a stop line no longer stops the run while independent work is left (see test_blockers.py)."""
        for line in ("needs input: which db?", "failed: tests", "BLOCKED: spending", "BLOCCATO: spesa"):
            p = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": "APPROVED: yes\n"})
            r = self.decide(p, last=f"Done.\n{line}")
            self.assertIn("Your last reply has a stop line, but independent work is left: record the item in "
                          ".planning/decisions.md as `BLOCKED: <box text>", r["reason"], line)
            self.assertIn("leave its box open and continue with the next independent box", r["reason"], line)
            self.assertIn('next item: "one"', r["reason"], line)

    def test_finished_and_verified_cleans_up(self):
        plan = "## Phase 1\n- [x] one\n"
        p = self.project(plan, dods={"phase-1.md": "APPROVED: yes\nVERIFIED: yes\n"})
        p.write(".autopilot.state", "{}")  # left over from earlier rounds
        self.assertIsNone(self.decide(p))
        self.assertFalse(p.exists(".autopilot"))
        self.assertFalse(p.exists(".autopilot.state"))

    def test_edit_needs_review(self):
        p = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": "APPROVED: yes\n"})
        p.edit()
        self.assertIn("not yet approved", self.decide(p)["reason"])
        p.bash('codex exec "review" < /dev/null > /tmp/codex-one.md 2>&1; tail /tmp/codex-one.md', "ok\nAPPROVED: yes")
        self.assertNotIn("not yet approved", self.decide(p)["reason"])

    def test_edit_after_approval_needs_new_review(self):
        p = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": "APPROVED: yes\n"})
        p.edit()
        p.bash("codex exec x > /tmp/codex-a.md; tail /tmp/codex-a.md", "APPROVED: yes")
        self.assertNotIn("not yet approved", self.decide(p)["reason"])
        p.edit("src/other.py")
        self.assertIn("not yet approved", self.decide(p)["reason"])

    def test_shell_writes_count_temporary_do_not(self):
        p = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": "APPROVED: yes\n"})
        p.bash("echo hi > /tmp/scratch.txt")
        self.assertNotIn("not yet approved", self.decide(p)["reason"])
        p.bash("sed -i '' s/a/b/ src/app.py")
        self.assertIn("not yet approved", self.decide(p)["reason"])
        q = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": "APPROVED: yes\n"})
        q.bash("php artisan make:model Invoice")
        self.assertIn("not yet approved", self.decide(q)["reason"])

    def test_ticking_the_plan_is_not_reviewed(self):
        p = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": "APPROVED: yes\n"})
        p.tool("Edit", {"file_path": p.plan}, "ok")
        self.assertNotIn("not yet approved", self.decide(p)["reason"])

    def test_mediation_after_three_no_rounds(self):
        p = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": "APPROVED: yes\n"})
        p.edit()
        p.bash("codex exec r1 > /tmp/codex-a.md; tail /tmp/codex-a.md", "APPROVED: no")
        p.bash("codex exec r2 > /tmp/codex-a.md; tail /tmp/codex-a.md", "APPROVED: no")
        p.bash("codex exec m > /tmp/codex-m.md; tail /tmp/codex-m.md", "MEDIATED: yes")
        self.assertIn("not yet approved", self.decide(p)["reason"])  # only two no rounds: mediation not valid
        p.bash("codex exec r3 > /tmp/codex-a.md; tail /tmp/codex-a.md", "APPROVED: no")
        r = self.decide(p)["reason"]
        self.assertIn("mediate", r)
        p.bash("codex exec m2 > /tmp/codex-m.md; tail /tmp/codex-m.md", "MEDIATED: yes")
        self.assertNotIn("not yet approved", self.decide(p)["reason"])

    def test_last_verdict_wins_over_echoed_question(self):
        p = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": "APPROVED: yes\n"})
        p.edit()
        p.bash("codex exec q > /tmp/codex-a.md; tail /tmp/codex-a.md", "user: end with APPROVED: yes or no\n...\nAPPROVED: no")
        self.assertIn("not yet approved", self.decide(p)["reason"])

    def test_no_progress_never_stops_silently(self):
        """Phase 2: idle stops ask for a blocker, then for the summary; replaced the old silent exit and round cap."""
        p = self.project(PLAN_TWO_PHASES, dods={"phase-1.md": "APPROVED: yes\n"})
        results = [self.decide(p) for _ in range(hook.MAX_IDLE + 3)]
        self.assertTrue(all(r is not None for r in results))
        self.assertIn("No progress in the last 2 stops", results[hook.NO_PROGRESS]["reason"])
        self.assertIn("stops in a row without progress", results[-1]["reason"])

    def test_progress_resets_the_idle_count(self):
        """A long run that keeps advancing is never stopped by the cap."""
        p = self.project("## Phase 1\n" + "".join(f"- [ ] box {i}\n" for i in range(40)),
                         dods={"phase-1.md": "APPROVED: yes\n"})
        for i in range(40):
            r = self.decide(p)
            self.assertIsNotNone(r)
            self.assertNotIn("without progress", r["reason"].split(":", 1)[1])
            plan = "## Phase 1\n" + "".join(f"- [{'x' if j <= i else ' '}] box {j}\n" for j in range(40))
            p.write(".planning/PLAN.md", plan)

    def test_unreadable_plan(self):
        p = self.project(PLAN_TWO_PHASES)
        p.write(".autopilot", "missing/PLAN.md\n")
        self.assertIn("plan not readable", self.decide(p)["reason"])


if __name__ == "__main__":
    unittest.main()
