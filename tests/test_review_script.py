"""bin/autopilot-review with a fake reviewer (Phase 2, box 4)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import Project, load_hook

hook = load_hook()
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPT = os.path.join(ROOT, "bin", "autopilot-review")
FAKE = r'''
import os, sys, time
state = os.path.join(os.environ["FAKE_DIR"], "calls")
n = int(open(state).read()) + 1 if os.path.exists(state) else 1
open(state, "w").write(str(n))
open(os.path.join(os.environ["FAKE_DIR"], f"prompt-{n}"), "w").write(sys.argv[-1])
open(os.path.join(os.environ["FAKE_DIR"], "pid"), "w").write(str(os.getpid()))
mode = os.environ["FAKE_MODE"]
if mode == "hang":
    time.sleep(60)
if mode == "bold" and n == 1:
    print("**APPROVED**: yes"); sys.exit(0)
if mode == "fail-once" and n == 1:
    print("crash"); sys.exit(3)
if mode == "empty-once" and n == 1:
    sys.exit(0)
if mode == "slow" or (mode == "slow-once" and n == 1):
    time.sleep(5)
if mode == "never":
    print("I have opinions but no verdict"); sys.exit(0)
print("1. a.py:3 missing check")
print("APPROVED: no" if mode == "no" else "APPROVED: yes")
'''


class ReviewScript(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="autopilot review ")
        self.fake = os.path.join(self.dir, "fake.py")
        with open(self.fake, "w") as f:
            f.write(FAKE)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def run_script(self, mode, *args, timeout="2"):
        env = dict(os.environ, FAKE_DIR=self.dir, FAKE_MODE=mode, TMPDIR=self.dir, AUTOPILOT_REVIEW_TIMEOUT=timeout,
                   AUTOPILOT_REVIEWER=f"{sys.executable} '{self.fake}'")
        return subprocess.run([sys.executable, SCRIPT, *args], env=env, cwd=self.dir, capture_output=True, text=True,
                              timeout=60)

    def calls(self):
        with open(os.path.join(self.dir, "calls")) as f:
            return int(f.read())

    def prompt_text(self, n=1):
        with open(os.path.join(self.dir, f"prompt-{n}")) as f:
            return f.read()

    def test_prompt_content(self):
        self.run_script("ok", "-m", "the parser", "box1", "src/a.py", "tests/test_a.py")
        p = self.prompt_text()
        self.assertIn("Do NOT run anything that changes state and do not modify files", p)
        self.assertIn("Reading files and read-only commands are allowed", p)
        self.assertIn("src/a.py, tests/test_a.py", p)
        self.assertIn("What to check: the parser", p)
        self.assertIn("Round 1: report only real problems", p)
        self.assertIn("APPROVED colon followed by yes or no", p)
        self.assertIsNone(hook.VERDICT.search(p))  # the reviewer cannot echo a verdict from the prompt

    def test_later_round_prompt(self):
        self.run_script("ok", "-r", "2", "box1", "a.py")
        p = self.prompt_text()
        self.assertIn("check only that the findings of the previous round are fixed", p)
        self.assertNotIn("Round 1", p)

    def test_later_round_includes_previous_findings(self):
        self.run_script("no", "box1", "a.py")
        self.run_script("ok", "-r", "2", "box1", "a.py")
        p = self.prompt_text(2)
        self.assertIn("End of the previous round's output", p)
        self.assertIn("a.py:3 missing check", p)

    def test_verdict_the_hook_cannot_see_is_retried(self):
        r = self.run_script("bold", "box1", "a.py")
        self.assertEqual((r.returncode, self.calls()), (0, 2))

    def test_killed_wrapper_takes_the_reviewer_down(self):
        import signal
        import time
        env = dict(os.environ, FAKE_DIR=self.dir, FAKE_MODE="hang", TMPDIR=self.dir,
                   AUTOPILOT_REVIEWER=f"{sys.executable} '{self.fake}'")
        proc = subprocess.Popen([sys.executable, SCRIPT, "box1", "a.py"], env=env, cwd=self.dir,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pid_file = os.path.join(self.dir, "pid")
        for _ in range(100):
            if os.path.exists(pid_file) and os.path.getsize(pid_file):
                break
            time.sleep(0.05)
        with open(pid_file) as f:
            child = int(f.read())
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=10)
        for _ in range(100):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            self.fail("the reviewer survived the wrapper")

    def test_success_saves_and_prints(self):
        r = self.run_script("ok", "box1", "a.py")
        self.assertEqual(r.returncode, 0)
        self.assertIn("APPROVED: yes", r.stdout)
        with open(os.path.join(self.dir, "review-box1.md")) as f:
            self.assertIn("APPROVED: yes", f.read())
        self.assertEqual(self.calls(), 1)

    def test_retry_after_failure(self):
        r = self.run_script("fail-once", "box1", "a.py")
        self.assertEqual((r.returncode, self.calls()), (0, 2))
        self.assertIn("retrying once", r.stderr)

    def test_retry_after_empty_output(self):
        r = self.run_script("empty-once", "box1", "a.py")
        self.assertEqual((r.returncode, self.calls()), (0, 2))

    def test_timeout_then_retry(self):
        r = self.run_script("slow-once", "box1", "a.py", timeout="1")
        self.assertEqual((r.returncode, self.calls()), (0, 2))
        self.assertIn("timeout", r.stderr)

    def test_gives_up_after_two_attempts(self):
        r = self.run_script("never", "box1", "a.py")
        self.assertEqual((r.returncode, self.calls()), (1, 2))
        self.assertIn("no verdict after 2 attempts", r.stderr)

    def test_bad_name(self):
        r = self.run_script("ok", "../x", "a.py")
        self.assertEqual(r.returncode, 2)

    def test_verdict_recognised_by_the_hook(self):
        out = self.run_script("no", "box1", "a.py").stdout
        p = Project("## Phase 1\n- [ ] one\n", dods={"phase-1.md": "APPROVED: yes\n"})
        try:
            p.edit("src/a.py")
            p.bash("autopilot-review box1 src/a.py", out)
            self.assertEqual(hook.review_status(p.events, p.plan), (True, 1))
            p.bash("autopilot-review -r 2 -m 'the fix' box1 src/a.py", out)
            p.bash("tail /tmp/review-box1.md", out)  # re-reading the wrapper's output is not another round
            self.assertEqual(hook.review_status(p.events, p.plan), (True, 2))
            p.bash("autopilot-review -r 2 box1 src/a.py", out.replace("APPROVED: no", "APPROVED: yes"))
            self.assertEqual(hook.review_status(p.events, p.plan), (False, 0))
        finally:
            p.cleanup()


if __name__ == "__main__":
    unittest.main()
