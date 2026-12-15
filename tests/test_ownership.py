"""Session ownership (Phase 2, box 1)."""
import json
import os
import subprocess
import sys
import unittest

from helpers import HOOK, PLAN_TWO_PHASES, Project, load_hook

hook = load_hook()


class Ownership(unittest.TestCase):
    def setUp(self):
        self.p = Project(PLAN_TWO_PHASES)

    def tearDown(self):
        self.p.cleanup()

    def owner(self):
        return hook.read(os.path.join(self.p.dir, ".autopilot.owner")).strip()

    def state(self):
        return hook.read(os.path.join(self.p.dir, ".autopilot.state")) or None

    def test_first_session_adopts_the_run(self):
        self.assertIsNotNone(hook.decide(self.p.data(session="owner"), self.p.dir))
        self.assertEqual(self.owner(), "owner")

    def test_other_session_never_blocks_nor_touches_state(self):
        hook.decide(self.p.data(session="owner"), self.p.dir)
        before = self.state()
        for _ in range(3):
            self.assertIsNone(hook.decide(self.p.data(session="intruder"), self.p.dir))
        self.assertEqual(self.state(), before)
        self.assertEqual(self.owner(), "owner")
        self.assertIsNotNone(hook.decide(self.p.data(session="owner"), self.p.dir))

    def test_owner_line_in_marker(self):
        self.p.write(".autopilot", ".planning/PLAN.md\nsession: abc\n")
        self.assertIsNone(hook.decide(self.p.data(session="other"), self.p.dir))
        self.assertIsNone(self.state())
        self.assertIsNotNone(hook.decide(self.p.data(session="abc"), self.p.dir))

    def test_skill_writes_the_session_line(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "skills", "autopilot", "SKILL.md")) as f:
            self.assertIn("`session: ${CLAUDE_SESSION_ID}` on the second", f.read())

    def test_marker_with_session_wins_over_an_earlier_stop_of_another_session(self):
        self.p.write(".autopilot", ".planning/PLAN.md\nsession: starter\n")
        self.assertIsNone(hook.decide(self.p.data(session="other"), self.p.dir))  # stops first, still ignored
        self.assertEqual(self.owner(), "")
        self.assertIsNotNone(hook.decide(self.p.data(session="starter"), self.p.dir))

    def test_unsubstituted_placeholder_falls_back_to_adoption(self):
        self.p.write(".autopilot", ".planning/PLAN.md\nsession: ${CLAUDE_SESSION_ID}\n")
        self.assertIsNotNone(hook.decide(self.p.data(session="first"), self.p.dir))
        self.assertIsNone(hook.decide(self.p.data(session="second"), self.p.dir))

    def test_missing_session_id_does_not_adopt(self):
        hook.decide(self.p.data(session=""), self.p.dir)
        self.assertEqual(self.owner(), "")

    def test_concurrent_stops_have_one_owner(self):
        """Eight sessions stop at the same moment: exactly one adopts the run and blocks."""
        procs = []
        for i in range(8):
            data = json.dumps(self.p.data(session=f"s{i}"))
            procs.append(subprocess.Popen([sys.executable, HOOK], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          text=True))
            procs[-1].stdin.write(data)
        for proc in procs:  # release all eight at once: each hook waits for EOF on stdin
            proc.stdin.close()
        outputs = []
        for proc in procs:
            outputs.append(proc.stdout.read())
            proc.stdout.close()
            proc.wait()
        blocking = [o for o in outputs if o.strip()]
        self.assertEqual(len(blocking), 1)
        self.assertIn(self.owner(), {f"s{i}" for i in range(8)})
        leftovers = [f for f in os.listdir(self.p.dir) if f.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_claim_after_both_read_no_owner(self):
        """The race the claim protects against: two sessions both saw no owner, both claim; one wins for both."""
        marker = os.path.join(self.p.dir, ".autopilot")
        self.assertEqual(hook.read_marker(marker)[1], None)
        first = hook.claim_owner(marker, "a")
        second = hook.claim_owner(marker, "b")
        self.assertEqual((first, second), ("a", "a"))

    def test_finished_run_removes_owner(self):
        self.p.write(".planning/PLAN.md", "## Phase 1\n- [x] one\n")
        self.p.write(".planning/dod/phase-1.md", "APPROVED: yes\nVERIFIED: yes\n")
        self.assertIsNone(hook.decide(self.p.data(session="owner"), self.p.dir))
        self.assertFalse(self.p.exists(".autopilot.owner"))


if __name__ == "__main__":
    unittest.main()
