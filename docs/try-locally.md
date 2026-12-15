# Try it locally next to another autopilot

For an owner who already runs another autopilot (for example an older private version with its own Stop hook and
its own marker file) and wants to try this plugin without disturbing runs in progress.

## Rules

- Try it in a **separate test project**: a fresh directory or a throwaway clone, with no marker of the other
  autopilot (for example no `.autopilota` file). Never start it in a project where another autopilot is active.
- Load the plugin **for one session only** with `--plugin-dir`: nothing is installed, no settings file changes, and
  sessions started without the flag do not see it.

## Steps

```bash
mkdir -p ~/autopilot-trial && cd ~/autopilot-trial && git init -b main
# write a small plan in .planning/PLAN.md with "## Phase 1" and a few "- [ ]" boxes, then commit it
claude --plugin-dir /path/to/autopilot-skill
```

Accept the workspace trust dialog when Claude Code shows it: until then the project's `.claude/settings.json` allow
rules are ignored (headless `claude -p` sessions never show it; see `docs/safety.md`).

In that session run `/autopilot:autopilot .planning/PLAN.md`. If you edit the plugin while the session is open, run
`/reload-plugins`.

## Why the two hooks do not interfere

Each Stop hook acts only on its own marker in the session's working directory: this plugin only on `.autopilot` (and
only for the session written in it), the other autopilot only on its own marker. In the test project only `.autopilot`
exists, so the other hook lets every stop through; in your other projects there is no `.autopilot`, so this hook does
nothing there, even in a session that loaded the plugin.

To check: in the test session, `ls -a` shows `.autopilot`, `.autopilot.state` and no marker of the other autopilot;
in a project where the other autopilot runs, `ls -a` shows no `.autopilot`.

## Remove it

- End a run: `/autopilot:autopilot stop` (removes `.autopilot`, `.autopilot.state`, `.autopilot.owner`).
- Unload the plugin: start `claude` without `--plugin-dir`.
- Delete the test project when done.

If you installed it from the marketplace instead, remove it with `claude plugin uninstall autopilot@autopilot-skill`
and `claude plugin marketplace remove autopilot-skill`.

Official references: [develop without a marketplace](https://code.claude.com/docs/en/plugins/create#develop-without-a-marketplace),
[plugin CLI](https://code.claude.com/docs/en/plugins/cli-reference).
