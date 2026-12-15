# autopilot

A Claude Code plugin that runs a phased plan to the end without stopping. Each phase gets a Definition of Done, every
step is checked by an external reviewer, disagreements are mediated after three rounds, and the run stops only for
decisions that really belong to you.

It is a skill (`/autopilot:autopilot <plan>`) plus a Stop hook: whenever Claude tries to end its turn, the hook reads
the plan and the transcript and tells Claude what comes next, until the plan is finished and verified.

## What it does

1. **Kickoff.** Before the run, Claude asks the open product questions the plan does not settle, all at once. After
   the run starts it never asks: anything still open is decided and recorded in `assumptions.md` next to the plan.
2. **Per phase**, in order:
   - a **Definition of Done** in `dod/phase-N.md` (or `dod/phase-single.md`), approved by the reviewer;
   - **box by box**: implement, test, review until `APPROVED: yes`, tick the box, one commit per box;
   - a **final check** of every DoD criterion with the reviewer, then `VERIFIED: yes` in the DoD.
3. **Reviews.** A change made after the last approval needs a new review. After three rounds with `APPROVED: no`,
   Claude mediates with the reviewer finding by finding and records `MEDIATED: yes`.
4. **Blockers do not stop the run.** Anything that needs your authorisation is written to `decisions.md` as
   `BLOCKED: <box text> — <what is needed>`, and the run moves on to every box that does not depend on it, also in
   later phases. When nothing independent is left, it stops once, with one `BLOCKED:` summary of everything pending.
5. **Long waits** (CI runs, rate limits) go in the background: Claude writes `WAITING: <box text>` and works on the
   next box; when only waits are left, the turn ends and the task notification resumes the run.

The work happens on a dedicated branch, never on `main`.

## Install

As a plugin, from this repository's marketplace:

```bash
claude plugin marketplace add alestormoody/autopilot-skill
claude plugin install autopilot@autopilot-skill
```

To try it from a local checkout for one session only, without installing anything:
`claude --plugin-dir /path/to/autopilot-skill` (see [docs/try-locally.md](docs/try-locally.md)).

Manually, by copying the skill and the hook and registering the hook in `settings.json`: see
[docs/manual-install.md](docs/manual-install.md).

Requirements: Python 3.8+ (standard library only), git, and a reviewer CLI (Codex CLI by default).

## Use

Write a plan with `## Phase N` sections and `- [ ]` boxes (a plain numbered list is turned into boxes first), then:

```
/autopilot:autopilot .planning/PLAN.md
```

`/autopilot:autopilot stop` ends a run: it removes `.autopilot`, `.autopilot.state` and `.autopilot.owner`.

A box can declare a dependency: `- [ ] Refunds (after: Payment provider)` or `(after: phase 1)`. Boxes without one are
independent of blocked boxes.

## Configuration

| Setting | Default | Meaning |
|---|---|---|
| `AUTOPILOT_REVIEWER` (environment) or `"reviewer"` in `.autopilot.json` | `codex exec` | Reviewer command; the prompt is passed as its last argument |
| `AUTOPILOT_REVIEW_TIMEOUT` | `285` | Seconds per attempt of `autopilot-review`; two attempts fit in the Bash tool's 600 s limit |
| `AUTOPILOT_MAX_IDLE` | `5` (at most `7`) | Stops in a row without progress before the final summary is required |

`autopilot-ctl start <plan> <session id>` and `autopilot-ctl stop` (also in `bin/`) start and stop a run as single
simple commands, so one permission rule covers them: they write only the run's files and create the work branch.

`autopilot-review [-r ROUND] [-m "WHAT TO CHECK"] <name> <files...>` (in the plugin's `bin/`) runs the reviewer with a
read-only prompt and the round rules, applies the timeout, retries once on failure or empty output, saves
`review-<name>.md` in the temporary directory and prints it. The hook recognises the reviewer's program, the wrapper
and `review-<name>.md` files, and reads only the last verdict line (`APPROVED:` or `MEDIATED:`).

Files of a run: `.autopilot` (plan path and owning session), `.autopilot.state`, `.autopilot.owner` at the project
root (add `.autopilot*` to `.git/info/exclude`); `dod/`, `decisions.md` and `assumptions.md` next to the plan.

## Safety model

What it never does on its own: publish (push, pull requests, releases, messages), touch production, delete
permanently, spend money. Those are recorded as blockers for you. A pull request is opened only when the plan or you
allow it. Details in [docs/safety.md](docs/safety.md).

- **Workspace trust.** Claude Code applies a project's `.claude/settings.json` allow rules only after you accept the
  workspace trust dialog for that folder (shown in interactive sessions, not in `claude -p`): open the project once
  with `claude`, or use an untracked `.claude/settings.local.json` (in a real `.claude` directory).
- **Allow rules match command text; they are not a sandbox.** The example rules in
  `examples/settings.permissions.json` cover routine local work only: exact test, build and lint commands,
  `git add`, `git commit`, reading files.
- **Tests and builds run the repository's own scripts**, so use the examples only on code you trust.
- **`git push` and `gh pr create` are an explicit opt-in** (`examples/settings.opt-in.json`, exact commands only), for
  owners who accept one pull request per phase without being asked.
- **Events.** The plugin uses the Stop event only. Stop does not fire when you interrupt Claude, and API errors fire
  `StopFailure`, whose output Claude Code ignores: in both cases send any message to resume. After a context
  compaction the hook re-scans the transcript and keeps unreviewed changes pending. Claude Code itself ends a turn
  after 8 Stop-hook continuations in a row without a tool call; the idle cap stays below that.
  Tested with Claude Code 2.1.347 (`engines` requires 2.1.323 or later).
- **Sessions.** The run belongs to the session that started it; other sessions in the same directory are ignored.

## How it compares

- **[Ralph Loop](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/ralph-loop)** (official
  plugin): its Stop hook feeds the *same prompt* back on every exit until Claude outputs a completion promise or a
  maximum number of iterations is reached. Autopilot instead derives the next step from the plan's boxes, requires an
  approved Definition of Done per phase and an external review of every change, and ends on verified phases or an
  explicit list of blockers rather than a promise phrase.
- **[review-loop](https://github.com/hamelsmu/claude-review-loop)**: after Claude finishes a task, its Stop hook has
  Claude run a Codex review (up to four parallel Codex agents) and address the findings, once per task. The
  **[Codex plugin](https://github.com/openai/codex-plugin-cc)** has an optional review gate that runs a targeted
  Codex review from a Stop hook and blocks the stop if it finds issues. Autopilot keeps reviewing until approval or
  mediation, on every box of a multi-phase plan, with any reviewer CLI, and keeps going past blockers.

## Tests

```bash
python3 -m unittest discover -s tests -v
claude plugin validate .
```

## License

MIT
