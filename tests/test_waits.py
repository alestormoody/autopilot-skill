"""Long waits in the background (Phase 2, box 6)."""
import json
import os
import unittest

from helpers import Project, load_hook

hook = load_hook()
OK = "APPROVED: yes\n"
PLAN = "## Phase 1\n- [ ] ci green\n- [ ] docs\n"
TASK = [{"id": "t1", "type": "shell", "status": "running", "description": "watch CI", "command": "gh run watch 1"}]


class Waits(unittest.TestCase):
    def setUp(self):
        self.p = Project(PLAN, dods={"phase-1.md": OK})

    def tearDown(self):
        self.p.cleanup()

    def decide(self, last="ok", tasks=None, crons=None):
        data = self.p.data(last=last)
        if tasks is not None:
            data["background_tasks"] = tasks
        if crons is not None:
            data["session_crons"] = crons
        return hook.decide(data, self.p.dir)

    def idle(self):
        with open(os.path.join(self.p.dir, ".autopilot.state")) as f:
            return json.load(f)["idle"]

    def test_waiting_box_is_skipped_while_the_task_runs(self):
        reason = self.decide(last="WAITING: ci green — run 1", tasks=TASK)["reason"]
        self.assertIn('next item: "docs"', reason)

    def test_waiting_is_remembered_across_replies(self):
        self.decide(last="WAITING: ci green", tasks=TASK)
        self.assertIn('next item: "docs"', self.decide(last="working on docs", tasks=TASK)["reason"])
        self.p.write(".planning/PLAN.md", "## Phase 1\n- [ ] ci green\n- [x] docs\n")
        self.assertIsNone(self.decide(last="docs done and reviewed", tasks=TASK))
        # the task ended: the box is offered again and the memory is cleared
        self.assertIn('next item: "ci green"', self.decide(last="CI finished", tasks=[])["reason"])
        self.assertIn('next item: "ci green"', self.decide(last="still here", tasks=TASK)["reason"])

    def test_waiting_line_without_background_work_is_ignored(self):
        self.assertIn('next item: "ci green"', self.decide(last="WAITING: ci green", tasks=[])["reason"])

    def test_only_waits_left_lets_the_turn_end(self):
        self.p.write(".planning/PLAN.md", "## Phase 1\n- [ ] ci green\n- [x] docs\n")
        self.assertIsNone(self.decide(last="WAITING: ci green", tasks=TASK))
        self.assertTrue(self.p.exists(".autopilot"))

    def test_scheduled_wakeup_counts_as_waiting(self):
        self.p.write(".planning/PLAN.md", "## Phase 1\n- [ ] ci green\n")
        crons = [{"id": "c1", "schedule": "*/5 * * * *", "recurring": True, "prompt": "check CI"}]
        self.assertIsNone(self.decide(last="WAITING: ci green", crons=crons))

    def test_only_waits_left_but_review_pending_keeps_going(self):
        self.p.write(".planning/PLAN.md", "## Phase 1\n- [ ] ci green\n- [x] docs\n")
        self.p.edit("src/a.py")
        self.assertIn("not yet approved", self.decide(last="WAITING: ci green", tasks=TASK)["reason"])

    def test_waiting_is_not_idle(self):
        for _ in range(hook.NO_PROGRESS + 2):
            r = self.decide(last="WAITING: ci green", tasks=TASK)
            self.assertIsNotNone(r)
            self.assertEqual(self.idle(), 0)

    def test_without_waiting_repeated_stops_are_idle(self):
        self.decide()
        self.decide()
        self.assertEqual(self.idle(), 1)


if __name__ == "__main__":
    unittest.main()
