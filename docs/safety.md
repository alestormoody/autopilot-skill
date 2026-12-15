# Safety notes

## Permissions

`examples/settings.permissions.json` lists `permissions.allow` rules for routine local development only: reading
files, starting and stopping a run with the plugin's `autopilot-ctl` (it writes only the run's own files and
creates the work branch with a plain `git switch -c`), the usual test, build and lint commands written out exactly (no wildcard, so no extra flags such as
`npm test --script-shell=...` or `make --eval=...`), and local git work (add, commit). There is no rule for `git switch -c` or `git checkout -b`: they accept flags such
as `--discard-changes` or `-f` that drop local changes, so the branch is created inside `autopilot-ctl start`, which
passes no such flag. Read-only
git commands (`git status`, `git diff`, `git log`) are already allowed by Claude Code. Add the exact test command of
your project if it is not in the list. Merge the rules you want into your project's `.claude/settings.json`, so auto
mode and the default permission mode stop asking for routine steps of a run.

**Workspace trust first.** Claude Code applies the `allow` rules of a project's `.claude/settings.json` only after you
have accepted the workspace trust dialog for that folder, which appears when you open it in an interactive session.
`claude -p` and SDK sessions do not show the dialog, so in a folder you never opened interactively those rules are
ignored. Open the project once with `claude` and accept, or put the rules in `.claude/settings.local.json`, which
Claude Code applies without the trust step while the file stays untracked and `.claude` is a real directory, not a
link (see "When your local settings file needs trust" on the same page). See
https://code.claude.com/docs/en/permissions#project-allow-rules-and-workspace-trust

- **Allow rules match command text; they are not a sandbox.** `Bash(npm test)` lets `npm test` run whatever the
  project's `test` script does. Read the official permission rules before widening them:
  https://code.claude.com/docs/en/permissions
- **Tests and builds run the repository's own scripts.** The examples assume you trust the code of the repository you
  run the autopilot on. Do not use them on code you have not read.
- **Nothing that publishes or changes remote state is in the default list:** no `git push`, `gh pr create`,
  releases, deploys, production commands, deletions (`rm`, `git branch -D`, `git reset --hard`, `git switch -f`),
  package installs or other network access (also `go` and `cargo` builds, which may download dependencies), nothing
  that spends money. Without a rule, Claude Code asks (or, in auto mode, its classifier decides), and the autopilot
  records anything that needs your authorisation as a blocker in `decisions.md` and moves on.

### Opt-in

`examples/settings.opt-in.json` is for owners who accept more autonomy:

- `Bash(autopilot-review *)` runs the configured reviewer without asking. The reviewer usually calls a remote model:
  the files it reads leave your machine.
- `Bash(git push -u origin HEAD)` and `Bash(gh pr create --fill)` let the agent push the branch it is on to your
  `origin` remote and open a pull request for it (title and body from the commits, default base branch, current
  repository) without asking. They are exact commands: any other form, such as `--force`, `--delete` or `--repo`,
  still asks. Add them only if you accept one pull request per phase without being asked; the skill opens a pull
  request only when the plan or you allow it.

## When the run stops

The Stop hook never lets a run end silently. It lets the session stop only when the plan is finished and verified,
when only background waits are left (their notification resumes the run), or when no independent box is left and the
last reply lists every blocker of `decisions.md` on `BLOCKED:` lines. Stops in a row without progress (no box ticked,
no DoD or review result, no blocker recorded) first lead to a request to record the current box as a blocker; after
`AUTOPILOT_MAX_IDLE` of them (default 5, at most 7) the hook asks for the same final summary and only then lets the run end.

Claude Code itself ends a turn after 8 Stop-hook continuations in a row without a tool call; the hook cannot override
that limit. The default cap of 5 stays below it, and every recorded blocker or review is a tool call that resets
Claude Code's count.

## Events the hook handles

- **Stop** is the only event the plugin uses. Tool errors do not stop a run: the next Stop continues it.
- **Context compaction or a new transcript:** `.autopilot.state` keeps the review cursor with a fingerprint of the
  transcript, the pending-review flag and the review rounds. If the transcript is shorter or different, the hook
  re-scans it from the start, and changes recorded as unreviewed stay pending until a reviewer approval is seen.
- **Not handled:** Stop does not fire when you interrupt Claude (Esc), and API errors fire `StopFailure`, whose
  output Claude Code ignores. In both cases the run pauses; send any message (for example "continue") to resume it.

Tested with Claude Code 2.1.347. `plugin.json` declares `"engines": { "claude-code": ">=2.1.323" }`, the first
version that accepts the field; the Stop input fields `background_tasks` and `session_crons` are read only when
present.
