"""bin/autopilot-ctl: start and stop a run as single simple commands (v0.1.1)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import load_hook

hook = load_hook()
CTL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "autopilot-ctl")
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid")


class Ctl(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="autopilot ctl ")
        os.makedirs(os.path.join(self.dir, ".planning"))
        with open(os.path.join(self.dir, ".planning", "PLAN.md"), "w") as f:
            f.write("## Phase 1\n- [ ] one\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-qm", "plan")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, env=GIT_ENV, capture_output=True, text=True).stdout

    def ctl(self, *args):
        return subprocess.run([sys.executable, CTL, *args], cwd=self.dir, env=GIT_ENV, capture_output=True, text=True)

    def read(self, *parts):
        with open(os.path.join(self.dir, *parts)) as f:
            return f.read()

    def test_start_writes_marker_excludes_and_branches(self):
        for stale in (".autopilot.state", ".autopilot.owner"):
            with open(os.path.join(self.dir, stale), "w") as f:
                f.write("old")
        r = self.ctl("start", ".planning/PLAN.md", "sess-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read(".autopilot"), ".planning/PLAN.md\nsession: sess-1\n")
        self.assertEqual(hook.read_marker(os.path.join(self.dir, ".autopilot")), (".planning/PLAN.md", "sess-1"))
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".autopilot.state")))
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".autopilot.owner")))
        self.assertIn(".autopilot*", self.read(".git", "info", "exclude").splitlines())
        self.assertEqual(self.git("branch", "--show-current").strip(), "autopilot/plan")
        self.assertEqual(self.git("status", "--porcelain"), "")  # the run's files are excluded from git

    def test_start_twice_keeps_one_exclude_line_and_the_branch(self):
        self.ctl("start", ".planning/PLAN.md", "a")
        self.ctl("start", ".planning/PLAN.md", "b")
        self.assertEqual(self.read(".git", "info", "exclude").splitlines().count(".autopilot*"), 1)
        self.assertEqual(self.git("branch", "--show-current").strip(), "autopilot/plan")

    def test_new_branch_name_when_taken(self):
        self.git("branch", "autopilot/plan")
        self.ctl("start", ".planning/PLAN.md", "a")
        self.assertEqual(self.git("branch", "--show-current").strip(), "autopilot/plan-2")

    def test_uncommitted_changes_are_kept(self):
        for name in ("staged.txt", "unstaged.txt"):
            with open(os.path.join(self.dir, name), "w") as f:
                f.write("committed")
        self.git("add", "-A")
        self.git("commit", "-qm", "files")
        with open(os.path.join(self.dir, "staged.txt"), "w") as f:
            f.write("staged change")
        self.git("add", "staged.txt")
        with open(os.path.join(self.dir, "unstaged.txt"), "w") as f:
            f.write("unstaged change")
        with open(os.path.join(self.dir, "new.txt"), "w") as f:
            f.write("untracked")
        r = self.ctl("start", ".planning/PLAN.md", "a")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("branch", "--show-current").strip(), "autopilot/plan")
        self.assertEqual(self.read("staged.txt"), "staged change")
        self.assertEqual(self.read("unstaged.txt"), "unstaged change")
        self.assertEqual(self.read("new.txt"), "untracked")
        self.assertEqual(self.git("diff", "--cached", "--name-only").split(), ["staged.txt"])
        self.assertEqual(self.git("diff", "--name-only").split(), ["unstaged.txt"])

    def test_failed_branch_starts_no_run(self):
        self.git("branch", "autopilot")  # a ref named autopilot blocks autopilot/plan
        with open(os.path.join(self.dir, ".autopilot.state"), "w") as f:
            f.write("old")
        r = self.ctl("start", ".planning/PLAN.md", "a")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".autopilot")))
        self.assertTrue(os.path.exists(os.path.join(self.dir, ".autopilot.state")))  # nothing touched
        self.assertEqual(self.git("branch", "--show-current").strip(), "main")

    def test_links_are_replaced_not_followed(self):
        target = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        target.write("keep me")
        target.close()
        try:
            for name in (".autopilot", ".autopilot.state"):
                os.symlink(target.name, os.path.join(self.dir, name))
            self.assertEqual(self.ctl("start", ".planning/PLAN.md", "a").returncode, 0)
            self.assertFalse(os.path.islink(os.path.join(self.dir, ".autopilot")))
            self.assertFalse(os.path.lexists(os.path.join(self.dir, ".autopilot.state")))
            with open(target.name) as f:
                self.assertEqual(f.read(), "keep me")
        finally:
            os.remove(target.name)

    def test_placeholder_or_missing_session_writes_no_owner(self):
        self.ctl("start", ".planning/PLAN.md", "${CLAUDE_SESSION_ID}")
        self.assertEqual(self.read(".autopilot"), ".planning/PLAN.md\n")
        self.ctl("start", ".planning/PLAN.md")
        self.assertEqual(self.read(".autopilot"), ".planning/PLAN.md\n")

    def test_plan_must_exist_inside_the_project(self):
        self.assertNotEqual(self.ctl("start", "missing.md", "a").returncode, 0)
        outside = tempfile.NamedTemporaryFile(suffix=".md", delete=False)
        outside.close()
        try:
            r = self.ctl("start", outside.name, "a")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("inside the current project", r.stderr)
        finally:
            os.remove(outside.name)
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".autopilot")))

    def test_stop_removes_only_the_run_files(self):
        self.ctl("start", ".planning/PLAN.md", "a")
        for name in (".autopilot.state", ".autopilot.owner"):
            with open(os.path.join(self.dir, name), "w") as f:
                f.write("x")
        r = self.ctl("stop")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(sorted(f for f in os.listdir(self.dir) if f.startswith(".autopilot")), [])
        self.assertTrue(os.path.exists(os.path.join(self.dir, ".planning", "PLAN.md")))

    def test_bad_usage(self):
        for args in ((), ("start",), ("stop", "x"), ("go",)):
            self.assertNotEqual(self.ctl(*args).returncode, 0, args)


if __name__ == "__main__":
    unittest.main()
