# Manual install (without the plugin system)

Use this when you prefer to copy files instead of installing the plugin.

1. Copy the skill: `skills/autopilot/` to `~/.claude/skills/autopilot/` (user-wide) or to
   `<project>/.claude/skills/autopilot/` (one project).
2. Copy the hook script, for example to `~/.claude/hooks/autopilot_stop.py`.
3. Register the Stop hook in `~/.claude/settings.json` (or `<project>/.claude/settings.json`), merging it with any
   hooks you already have. Quote the path so directories with spaces work:

   ```json
   {
     "hooks": {
       "Stop": [
         {
           "hooks": [
             { "type": "command", "command": "python3 \"$HOME/.claude/hooks/autopilot_stop.py\"" }
           ]
         }
       ]
     }
   }
   ```

4. Reviewer: by default the autopilot calls `codex exec`, which must be on your `PATH`. To use another reviewer set
   `AUTOPILOT_REVIEWER` (for example `export AUTOPILOT_REVIEWER="claude -p"`) or put
   `{"reviewer": "claude -p"}` in `.autopilot.json` at the project root.
5. Copy `bin/autopilot-ctl` too: the skill starts and stops a run with it. The `autopilot-review` wrapper
   (`bin/autopilot-review`) is optional. With the plugin it is on the Bash tool's
   `PATH` automatically; with a manual install copy it to a directory on your `PATH` (for example `~/.local/bin/`)
   or call it by its absolute path. It is a wrapper around the reviewer: do not set it as the reviewer command.

Requirements: Python 3.8 or later (standard library only).
