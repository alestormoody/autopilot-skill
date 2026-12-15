"""Local install guide (Phase 3, box 3)."""
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def text(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


class TryLocally(unittest.TestCase):
    def test_try_locally_guide(self):
        guide = text("docs", "try-locally.md")
        for statement in ("--plugin-dir", "separate test project", ".autopilota", "/reload-plugins",
                          "claude plugin uninstall"):
            self.assertIn(statement, guide)

    def test_no_personal_references(self):
        self.assertIsNone(re.search(r"/(?:Users|home)/", text("docs", "try-locally.md")))


if __name__ == "__main__":
    unittest.main()
