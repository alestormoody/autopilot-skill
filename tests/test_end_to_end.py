"""End-to-end dry run (Phase 3, box 1).

A temporary git repository with a fake 2-phase plan; a simulated agent follows the skill's steps (real file edits, git
commits, `bin/autopilot-review` with a fake reviewer) and records them into a transcript shaped like Claude Code's;
the Stop hook runs through the command in hooks/hooks.json, as Claude Code would start it, after every turn.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REVIEW = os.path.join(ROOT, "bin", "autopilot-review")
with open(os.path.join(ROOT, "skills", "autopilot", "SKILL.md")) as _f:
    SKILL = _f.read()

PLAN = """# Plan

## Phase 1
1. Greeting module
2. Parser
3. Payment provider integration
4. Refunds (after: Payment provider)

## Phase 2
1. Docs
2. Changelog
"""
FAKE_REVIEWER = r'''
import os, sys
queue = os.path.join(os.environ["E2E_DIR"], "verdicts")
with open(queue) as f:
    lines = f.read().splitlines()
with open(queue, "w") as f:
    f.write("\n".join(lines[1:]))
print("Reviewed the files.")
print(lines[0])
'''


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="autopilot e2e ")
        self.repo = os.path.join(self.tmp, "my project")
        os.makedirs(os.path.join(self.repo, ".planning"))
        self.transcript = os.path.join(self.tmp, "session.jsonl")
        self.events, self.n = [], 0
        fake = os.path.join(self.tmp, "fake reviewer.py")
        with open(fake, "w") as f:
            f.write(FAKE_REVIEWER)
        self.env = dict(os.environ, E2E_DIR=self.tmp, TMPDIR=self.tmp, CLAUDE_PLUGIN_ROOT=ROOT,
                        AUTOPILOT_REVIEWER=f"{sys.executable} '{fake}'", GIT_AUTHOR_NAME="t",
                        GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
                        GIT_COMMITTER_EMAIL="t@example.invalid")
        self.env.pop("AUTOPILOT_MAX_IDLE", None)
        with open(os.path.join(ROOT, "hooks", "hooks.json")) as f:
            self.hook_command = json.load(f)["hooks"]["Stop"][0]["hooks"][0]["command"]
        self.git("init", "-q", "-b", "main")
        self.write(".planning/PLAN.md", PLAN)
        self.git("add", "-A")
        self.git("commit", "-qm", "Plan")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    # --- the simulated agent ------------------------------------------------------------------------------------
    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True,
                              text=True).stdout

    def record(self, name, inp, result):
        self.n += 1
        tid = f"toolu_{self.n:03d}"
        self.events.append({"type": "assistant", "sessionId": "s1", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
        self.events.append({"type": "user", "sessionId": "s1", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": [{"type": "text", "text": result}]}]}})

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        self.record("Write", {"file_path": path, "content": text}, "File created successfully")

    def append(self, rel, text):
        with open(os.path.join(self.repo, rel)) as f:
            self.write(rel, f.read() + text)

    def tick(self, box):
        path = os.path.join(self.repo, ".planning", "PLAN.md")
        with open(path) as f:
            text = f.read()
        new = text.replace(f"- [ ] {box}", f"- [x] {box}", 1)
        self.assertNotEqual(new, text, box)
        with open(path, "w") as f:
            f.write(new)
        self.record("Edit", {"file_path": path, "old_string": f"- [ ] {box}", "new_string": f"- [x] {box}"}, "ok")

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        self.record("Bash", {"command": f'git add -A && git commit -qm "{message}"'}, "")

    def review(self, name, files, *verdicts, round_no=1):
        with open(os.path.join(self.tmp, "verdicts"), "w") as f:
            f.write("\n".join(verdicts))
        r = subprocess.run([sys.executable, REVIEW, "-r", str(round_no), name, *files], cwd=self.repo, env=self.env,
                           capture_output=True, text=True, timeout=60)
        self.record("Bash", {"command": f"autopilot-review -r {round_no} {name} {' '.join(files)}",
                             "timeout": 600000}, r.stdout + r.stderr)
        return r

    def stop(self, last="Done."):
        """End the turn: Claude Code writes the transcript and runs the Stop hook with this input."""
        self.events.append({"type": "assistant", "sessionId": "s1", "message": {"role": "assistant", "content": [
            {"type": "text", "text": last}]}})
        with open(self.transcript, "w") as f:
            for e in self.events:
                f.write(json.dumps(e) + "\n")
        data = {"session_id": "s1", "transcript_path": self.transcript, "cwd": self.repo, "hook_event_name": "Stop",
                "stop_hook_active": True, "last_assistant_message": last, "background_tasks": [],
                "session_crons": []}
        r = subprocess.run(["/bin/sh", "-c", self.hook_command], input=json.dumps(data), cwd=self.repo,
                           env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        if not r.stdout.strip():
            return None
        out = json.loads(r.stdout)
        self.assertEqual(out["decision"], "block")  # Stop decision control: block keeps the session going
        return out["reason"]

    def box(self, text, src):
        """A box done the skill's way: implement, review until approved, tick, one commit."""
        self.write(src, f"# {text}\n")
        self.review(src.replace("/", "-"), [src], "APPROVED: yes")
        self.tick(text)
        self.commit(text)

    # --- the run ------------------------------------------------------------------------------------------------
    def test_full_run(self):
        # step 1: a numbered list becomes boxes, without changing its content
        self.assertIn("numbered list without boxes, turn it into boxes", SKILL)
        with open(os.path.join(self.repo, ".planning", "PLAN.md")) as f:
            text = f.read()
        boxed = re.sub(r"^\d+\. ", "- [ ] ", text, flags=re.M)
        self.write(".planning/PLAN.md", boxed)
        # step 3: marker with the owning session; step 4: dedicated branch, never main
        self.assertIn("`session: ${CLAUDE_SESSION_ID}`", SKILL)
        self.assertIn("dedicated branch", SKILL)
        self.assertIn("`autopilot-ctl start <plan> ${CLAUDE_SESSION_ID}`", SKILL)
        ctl = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "autopilot-ctl"), "start", ".planning/PLAN.md",
                              "s1"], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(ctl.returncode, 0, ctl.stderr)
        self.record("Bash", {"command": "autopilot-ctl start .planning/PLAN.md s1"}, ctl.stdout)
        self.commit("Plan as boxes")

        # Phase 1: Definition of Done first
        self.assertIn("phase 1: before development the Definition of Done", self.stop())
        self.write(".planning/dod/phase-1.md", "# DoD phase 1\n- greeting and parser tested\n")
        self.review("dod-1", [".planning/dod/phase-1.md"], "APPROVED: yes")
        self.append(".planning/dod/phase-1.md", "APPROVED: yes\n")
        self.commit("Phase 1 DoD")
        self.assertIn('phase 1, next item: "Greeting module"', self.stop())

        # a box approved at the first round
        self.write("src/greeting.py", "print('hi')\n")
        self.assertIn("not yet approved", self.stop("Greeting written."))  # the hook asks for the review
        self.review("greeting", ["src/greeting.py"], "APPROVED: yes")
        self.tick("Greeting module")
        self.commit("Greeting module")
        self.assertIn('next item: "Parser"', self.stop())

        # three rounds with APPROVED: no, then mediation
        self.write("src/parser.py", "def parse(s): return s\n")
        for n in (1, 2, 3):
            self.review("parser", ["src/parser.py"], "1. src/parser.py:1 no validation\nAPPROVED: no", round_no=n)
            reason = self.stop()
            self.assertIn("not yet approved", reason)
        self.assertIn("mediate with the reviewer", reason)
        self.assertNotIn("so far", reason)
        self.review("parser-mediation", ["src/parser.py"], "MEDIATED: yes")
        self.tick("Parser")
        self.commit("Parser")
        self.assertIn('next item: "Payment provider integration"', self.stop())

        # a blocker: recorded, the dependent box is skipped too, the run moves on to Phase 2
        self.assertIn("decisions.md", SKILL)
        self.write(".planning/decisions.md",
                   "# Decisions\n\n- BLOCKED: Payment provider integration — needs the provider account\n")
        self.commit("Record blocker")
        reason = self.stop()
        self.assertIn("phase 2: before development the Definition of Done", reason)
        self.assertNotIn("not yet approved", reason)  # recording a blocker is not work to review
        self.write(".planning/dod/phase-2.md", "# DoD phase 2\n- docs and changelog\n")
        self.review("dod-2", [".planning/dod/phase-2.md"], "APPROVED: yes")
        self.append(".planning/dod/phase-2.md", "APPROVED: yes\n")
        self.commit("Phase 2 DoD")
        self.assertIn('phase 2, next item: "Docs"', self.stop())
        self.box("Docs", "docs/index.md")
        self.assertIn('next item: "Changelog"', self.stop())
        self.box("Changelog", "CHANGELOG.md")

        # Phase 2 is complete and verified; Phase 1 stays incomplete because of the blocker
        reason = self.stop()
        self.assertIn("phase 2: every box is ticked, the final check is missing", reason)
        self.review("verify-2", [".planning/dod/phase-2.md"], "APPROVED: yes")
        self.append(".planning/dod/phase-2.md", "VERIFIED: yes\n")
        self.commit("Phase 2 verified")

        # nothing independent is left: the final stop needs the BLOCKED summary list
        reason = self.stop("All the work I can do is done.")
        self.assertIn("Write the final summary", reason)
        self.assertIsNone(self.stop("Summary.\nBLOCKED: Payment provider integration (provider account); "
                                    "Refunds waits on it"))
        self.assertTrue(os.path.exists(os.path.join(self.repo, ".autopilot")))  # resumable once unblocked

        # git: never main, one commit per ticked box, whose diff ticks that box
        self.assertIn("tick the box, commit.", SKILL)
        self.assertEqual(self.git("branch", "--show-current").strip(), "autopilot/plan")
        self.assertEqual(self.git("log", "main", "--format=%s").split(), ["Plan"])
        ticked = re.findall(r"^- \[x\] (.+)$", self.git("show", "HEAD:.planning/PLAN.md"), re.M)
        self.assertEqual(ticked, ["Greeting module", "Parser", "Docs", "Changelog"])
        for box in ticked:
            commits = [c for c in self.git("log", "main..HEAD", "--format=%H").split()
                       if f"+- [x] {box}" in self.git("show", c, "--", ".planning/PLAN.md")]
            self.assertEqual(len(commits), 1, box)

        # the `stop` argument removes the three files; then the hook lets the session stop
        self.assertIn("`.autopilot`, `.autopilot.state` and `.autopilot.owner`", SKILL)
        files = [os.path.join(self.repo, f) for f in (".autopilot", ".autopilot.state", ".autopilot.owner")]
        with open(files[0], "w") as f:  # a run adopted at the first stop (no session line) leaves an owner file
            f.write(".planning/PLAN.md\n")
        self.assertIsNotNone(self.stop("Resumed."))
        self.assertTrue(all(os.path.exists(p) for p in files))
        for p in files:
            os.remove(p)
        self.record("Bash", {"command": "rm -f .autopilot .autopilot.state .autopilot.owner"}, "")
        self.assertIsNone(self.stop("Autopilot stopped."))
        self.assertFalse(any(os.path.exists(os.path.join(self.repo, f))
                             for f in (".autopilot", ".autopilot.state", ".autopilot.owner")))


if __name__ == "__main__":
    unittest.main()
