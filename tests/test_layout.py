"""Plugin layout (Phase 1, box 3): manifests parse and the hooks.json command runs from a path with spaces."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


class Layout(unittest.TestCase):
    def test_manifest(self):
        with open(os.path.join(ROOT, ".claude-plugin", "plugin.json")) as f:
            manifest = json.load(f)
        self.assertEqual(manifest["name"], "autopilot")
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "skills", "autopilot", "SKILL.md")))

    def test_skill_frontmatter(self):
        with open(os.path.join(ROOT, "skills", "autopilot", "SKILL.md")) as f:
            head = f.read().split("---")[1]
        self.assertIn("name: autopilot", head)
        self.assertIn("description:", head)

    def test_kickoff_questions_before_the_run(self):
        """Phase 2, box 3: questions once, in one batch, before `.autopilot` is written; never after the start."""
        with open(os.path.join(ROOT, "skills", "autopilot", "SKILL.md")) as f:
            steps = [l for l in f.read().splitlines() if l[:1].isdigit()]
        kickoff = next(i for i, l in enumerate(steps) if "Kickoff questions" in l)
        marker = next(i for i, l in enumerate(steps) if "`.autopilot` at the project root" in l)
        self.assertLess(kickoff, marker)
        self.assertIn("single message", steps[kickoff])
        self.assertIn("never asks", steps[kickoff])
        self.assertIn("assumptions.md", steps[kickoff])

    def test_permission_examples(self):
        """Phase 2, box 5: the default list is local routine work only; publishing stays opt-in."""
        import re
        with open(os.path.join(ROOT, "examples", "settings.permissions.json")) as f:
            allow = json.load(f)["permissions"]["allow"]
        excluded = re.compile(r"push|gh |release|deploy|publish|\brm\b|-D\b|reset|clean|install|curl|wget|ssh|scp|"
                              r"rsync|docker|kubectl|terraform|npx|sudo|autopilot-review|make|go |cargo|Bash\(\*|^Bash$|\bgit \*", re.I)
        self.assertTrue(allow)
        for rule in allow:
            self.assertIsNone(excluded.search(rule), rule)
            if "*" in rule and rule != "Read(./**)":  # wildcards only on local git commands that cannot run code
                self.assertIn(rule, ("Bash(git add *)", "Bash(git commit *)", "Bash(autopilot-ctl start *)"))
        with open(os.path.join(ROOT, "examples", "settings.opt-in.json")) as f:
            opt_in = json.load(f)["permissions"]["allow"]
        self.assertEqual([r for r in opt_in if "push" in r or "gh " in r],
                         ["Bash(git push -u origin HEAD)", "Bash(gh pr create --fill)"])  # exact: no --force/--repo
        with open(os.path.join(ROOT, "docs", "safety.md")) as f:
            safety = f.read()
        for statement in ("not a sandbox", "repository's own scripts", "Opt-in"):
            self.assertIn(statement, safety)

    def test_hooks_json_runs_from_path_with_spaces(self):
        with open(os.path.join(ROOT, "hooks", "hooks.json")) as f:
            hooks = json.load(f)
        command = hooks["hooks"]["Stop"][0]["hooks"][0]["command"]
        self.assertIn('"${CLAUDE_PLUGIN_ROOT}"', command)
        tmp = tempfile.mkdtemp(prefix="plugin root with spaces ")
        project = tempfile.mkdtemp(prefix="project with spaces ")
        try:
            shutil.copytree(os.path.join(ROOT, "hooks"), os.path.join(tmp, "hooks"))
            with open(os.path.join(project, ".autopilot"), "w") as f:
                f.write("PLAN.md\n")
            with open(os.path.join(project, "PLAN.md"), "w") as f:
                f.write("## Phase 1\n- [ ] one\n")
            stdin = json.dumps({"session_id": "s", "transcript_path": "", "cwd": project})
            env = dict(os.environ, CLAUDE_PLUGIN_ROOT=tmp)
            out = subprocess.run(["/bin/sh", "-c", command], input=stdin, capture_output=True, text=True, env=env,
                                 timeout=30)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout)["decision"], "block")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.rmtree(project, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
