"""The hook on recorded transcripts (Phase 1, box 4): real event shapes, noise events and list-shaped results."""
import unittest

from helpers import PLAN_TWO_PHASES, Project, load_hook

hook = load_hook()
DOD = {"phase-1.md": "APPROVED: yes\n"}


class Transcripts(unittest.TestCase):
    def setUp(self):
        self.p = Project(PLAN_TWO_PHASES, dods=DOD)

    def tearDown(self):
        self.p.cleanup()

    def test_approved_cycle_has_nothing_pending(self):
        self.p.load_fixture("approved_cycle.jsonl")
        pending, no = hook.review_status(self.p.events, self.p.plan)
        self.assertEqual((pending, no), (False, 0))
        r = hook.decide(self.p.data(), self.p.dir)
        self.assertNotIn("not yet approved", r["reason"])
        self.assertIn('next item: "one"', r["reason"])  # the plan file itself was not ticked by the fixture

    def test_last_text_skips_tool_and_thinking_blocks(self):
        self.p.load_fixture("approved_cycle.jsonl")
        # events after the last text: thinking, a tool call and its result, a non-assistant blob with text
        self.p.events += [
            {"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "next", "signature": "x"}]}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t9", "name": "Bash",
                                                            "input": {"command": "ls"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t9", "content": "a"}]}},
            {"type": "api-request-blob", "message": {"content": [{"type": "text", "text": "BLOCKED: not a reply"}]}},
        ]
        self.assertEqual(hook.last_text(self.p.events), "Box one done and committed.")

    def test_mediation_transcript(self):
        self.p.load_fixture("mediation.jsonl")
        # round 1 = run + separate read; the cat is a re-read; rounds 2 and 3 run and read in one command
        pending, no = hook.review_status(self.p.events[:-2], self.p.plan)
        self.assertEqual((pending, no), (True, 3))
        pending, no = hook.review_status(self.p.events, self.p.plan)
        self.assertEqual((pending, no), (False, 0))

    def test_cursor_moves_only_after_approval(self):
        self.p.load_fixture("mediation.jsonl")
        hook.decide(self.p.data(), self.p.dir)
        import json
        import os
        with open(os.path.join(self.p.dir, ".autopilot.state")) as f:
            self.assertEqual(json.load(f)["line"], len(self.p.events))
        line = len(self.p.events)
        self.p.edit("src/later.py")
        for _ in range(2):  # the pending change survives repeated stops without approval
            self.assertIn("not yet approved", hook.decide(self.p.data(), self.p.dir)["reason"])
            with open(os.path.join(self.p.dir, ".autopilot.state")) as f:
                self.assertEqual(json.load(f)["line"], line)

    def test_garbage_lines_are_ignored(self):
        with open(self.p.transcript, "a") as f:
            f.write("not json\n{\"type\": \"assistant\", \"message\": {\"content\": \"plain\"}}\n")
        self.p.events = hook.read_transcript(self.p.transcript)
        self.assertEqual(hook.review_status(self.p.events, self.p.plan), (False, 0))
        self.assertEqual(hook.read_transcript("/nonexistent/transcript.jsonl"), [])


if __name__ == "__main__":
    unittest.main()
