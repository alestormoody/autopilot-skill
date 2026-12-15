"""Helpers for the hook tests: build a temporary project with a plan and a JSONL transcript."""
import importlib.util
import json
import os
import shutil
import tempfile

HOOK = os.path.join(os.path.dirname(__file__), "..", "hooks", "autopilot_stop.py")
FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def load_hook():
    spec = importlib.util.spec_from_file_location("autopilot_stop", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Project:
    """A temporary project directory with `.autopilot`, a plan and a transcript."""

    def __init__(self, plan_text, dods=None, marker=".autopilot"):
        self.dir = tempfile.mkdtemp(prefix="autopilot test ")  # a space in the path on purpose
        os.makedirs(os.path.join(self.dir, ".planning", "dod"))
        self.plan = os.path.join(self.dir, ".planning", "PLAN.md")
        self.write(".planning/PLAN.md", plan_text)
        for name, text in (dods or {}).items():
            self.write(f".planning/dod/{name}", text)
        if marker:
            self.write(marker, ".planning/PLAN.md\n")
        self.transcript = os.path.join(self.dir, "transcript.jsonl")
        self.events = []
        self.flush()

    def write(self, rel, text):
        with open(os.path.join(self.dir, rel), "w") as f:
            f.write(text)

    def exists(self, rel):
        return os.path.exists(os.path.join(self.dir, rel))

    def flush(self):
        with open(self.transcript, "w") as f:
            for e in self.events:
                f.write(json.dumps(e) + "\n")

    def say(self, text):
        self.events.append({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})
        self.flush()

    def tool(self, name, inp, result="", tool_id=None):
        tool_id = tool_id or f"t{len(self.events)}"
        self.events.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": tool_id, "name": name, "input": inp}]}})
        self.events.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": tool_id, "content": result}]}})
        self.flush()
        return tool_id

    def edit(self, rel="src/app.py"):
        return self.tool("Edit", {"file_path": os.path.join(self.dir, rel)}, "ok")

    def bash(self, command, result=""):
        return self.tool("Bash", {"command": command}, result)

    def load_fixture(self, name):
        with open(os.path.join(FIXTURES, name)) as f:
            for line in f:
                if line.strip():
                    self.events.append(json.loads(line.replace("$PROJECT", self.dir)))
        self.flush()

    def data(self, session="s1", last=None):
        d = {"session_id": session, "transcript_path": self.transcript, "cwd": self.dir}
        if last is not None:
            d["last_assistant_message"] = last
        return d

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


PLAN_TWO_PHASES = """# Plan

## Phase 1 - first
- [ ] one
- [ ] two

## Phase 2 - second
- [ ] three
"""
