"""README, docs, skill and code agree (Phase 3, boxes 2-3 and criterion 4)."""
import os
import re
import unittest

from helpers import load_hook

hook = load_hook()
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
MARKERS = (".autopilot", ".autopilot.state", ".autopilot.owner", "decisions.md", "assumptions.md", "dod/phase-N.md",
           "review-<name>.md", "BLOCKED:", "WAITING:", "APPROVED:", "MEDIATED:", "VERIFIED:")


def text(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


class Docs(unittest.TestCase):
    readme = text("README.md")
    skill = text("skills", "autopilot", "SKILL.md")
    safety = text("docs", "safety.md")
    review = text("bin", "autopilot-review")
    code = text("hooks", "autopilot_stop.py")

    def test_defaults_match_the_code(self):
        timeout = re.search(r'AUTOPILOT_REVIEW_TIMEOUT"\) or (\d+)', self.review).group(1)
        os.environ["AUTOPILOT_MAX_IDLE"] = "999"
        try:
            upper = hook.max_idle()
        finally:
            del os.environ["AUTOPILOT_MAX_IDLE"]
        self.assertIn(f"| `{hook.DEFAULT_REVIEWER}` |", self.readme)
        self.assertIn(f"| `{timeout}` |", self.readme)
        self.assertIn(f"| `{hook.MAX_IDLE}` (at most `{upper}`) |", self.readme)
        self.assertIn(f"(default {hook.MAX_IDLE}, at most {upper})", self.safety)
        self.assertIn(f"default {timeout},", self.review)
        self.assertIn(f"else `{hook.DEFAULT_REVIEWER}`", self.skill)
        wrapper_default = re.search(r'^DEFAULT_REVIEWER = "([^"]+)"', self.review, re.M).group(1)
        self.assertEqual(wrapper_default, hook.DEFAULT_REVIEWER)
        self.assertIn(f"by default the autopilot calls `{hook.DEFAULT_REVIEWER}`", text("docs", "manual-install.md"))
        self.assertIn(f"else `{hook.DEFAULT_REVIEWER}`", self.review)
        self.assertIn("8 Stop-hook continuations", self.readme)
        self.assertLess(upper, 8)

    def test_markers_documented_and_handled(self):
        for m in MARKERS:
            self.assertIn(m, self.readme, m)
            self.assertIn(m, self.skill, m)
        code = self.code + self.review
        for token in ("\".autopilot\"", "\".state\"", "\".owner\"", "decisions.md", "assumptions.md", "phase-{phase}.md",
                      "review-", "BLOCKED", "WAITING", "APPROVED", "MEDIATED", "VERIFIED"):
            self.assertIn(token, code, token)

    def test_environment_variables(self):
        for var in ("AUTOPILOT_REVIEWER", "AUTOPILOT_REVIEW_TIMEOUT", "AUTOPILOT_MAX_IDLE"):
            self.assertIn(var, self.readme, var)
            self.assertIn(var, self.code + self.review, var)
        self.assertIn(".autopilot.json", self.readme)

    def test_readme_sections(self):
        for heading in ("## What it does", "## Install", "## Configuration", "## Safety model", "## How it compares"):
            self.assertIn(heading, self.readme)
        for statement in ("not a sandbox", "repository's own scripts", "explicit opt-in", "StopFailure",
                          "Tested with Claude Code", "docs/manual-install.md", "docs/safety.md", "(after:"):
            self.assertIn(statement, self.readme)
        for link in ("github.com/anthropics/claude-plugins-official", "github.com/hamelsmu/claude-review-loop",
                     "github.com/openai/codex-plugin-cc"):
            self.assertIn(link, self.readme)

    def test_no_personal_references(self):
        personal = re.compile(r"/(?:Users|home)/|[\w.+-]+@(?!example\.invalid)[\w-]+\.[a-z]{2,}", re.I)  # paths, emails
        for parts in (("README.md",), ("docs", "safety.md"), ("docs", "manual-install.md"),
                      ("skills", "autopilot", "SKILL.md"), ("bin", "autopilot-review"), ("LICENSE",)):
            self.assertIsNone(personal.search(text(*parts)), parts)


if __name__ == "__main__":
    unittest.main()
