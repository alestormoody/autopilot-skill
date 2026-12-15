#!/usr/bin/env python3
"""Claude Code Stop hook: AUTOPILOT. While the active plan has open "- [ ]" boxes, Claude does not stop.

Activation: a `.autopilot` file in the project directory holding the plan path (relative or absolute).
The /autopilot skill creates it; deleting it turns the autopilot off.

Cycle for each phase of the plan ("## Phase N" sections; a plan without sections is a single phase):
1. DoD: before development, `dod/phase-N.md` next to the plan must contain `APPROVED: yes` (or `MEDIATED: yes`)
   obtained by discussing it with the reviewer.
2. Development box by box; every change must be checked by the reviewer, with `APPROVED: yes` read in the output
   of a command (tool_result). After 3 rounds with `APPROVED: no` the agent mediates with the reviewer and records
   `MEDIATED: yes`: no waiting for the user.
3. Phase close: with every box ticked, the DoD must contain `VERIFIED: yes` (final check of all criteria with the
   reviewer) before moving to the next phase.

4. Blockers: an action that needs the user's authorisation is recorded in decisions.md as `BLOCKED: <box> — <need>`;
   the run moves to the next independent box (`(after: ...)` dependencies are respected).

It still lets the session stop when: no independent box is left and the last reply lists every blocker on `BLOCKED:`
lines; the plan is finished and verified; only background waits are left; after MAX_IDLE stops in a row without
progress (AUTOPILOT_MAX_IDLE), once the same final summary is written. It never stops silently.

Italian result lines (`APPROVATO: sì`, `MEDIATO: sì`, `VERIFICATA: sì`, `BLOCCATO:`) are accepted for compatibility.
"""
import hashlib
import json
import os
import re
import shlex
import sys

NO_PROGRESS = 2  # stops in a row without progress before the hook asks to record the box as a blocker
MAX_IDLE = 5  # stops in a row without progress before the final summary is required (below Claude Code's 8)
REVIEW_ROUNDS = 3
YES = r"\s*:\s*(?:yes|s[iì])\b"
STOP_OK = re.compile(r"^\s*(needs input|failed|BLOCKED|BLOCCATO)\s*:", re.I | re.M)
BOX = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+(.+)$")
PHASE = re.compile(r"^#{2,4}\s+(?:Phase|Fase)\s+(\d+)", re.I)
APPROVED = r"(?:APPROVED|APPROVATO)"
MEDIATED = r"(?:MEDIATED|MEDIATO)"
APPROVED_YES = re.compile(APPROVED + YES, re.I)
APPROVED_NO = re.compile(APPROVED + r"\s*:\s*no\b", re.I)
MEDIATED_YES = re.compile(MEDIATED + YES, re.I)
VERDICT = re.compile(r"(?:" + APPROVED + "|" + MEDIATED + r")\s*:\s*(?:yes|s[iì]|no)\b", re.I)
DOD_OK = re.compile(r"^\s*(?:" + APPROVED + "|" + MEDIATED + ")" + YES, re.I | re.M)
BLOCKER = re.compile(r"^\s*[-*]?\s*(?:BLOCKED|BLOCCATO)\s*:\s*(.+?)\s+(?:\u2014|--)\s+\S", re.I | re.M)
WAITING = re.compile(r"^\s*[-*]?\s*(?:WAITING|IN ATTESA)\s*:\s*(.+?)(?:\s+(?:\u2014|--)\s+.*)?$", re.I | re.M)
AFTER = re.compile(r"\((?:after|dopo)\s*:\s*([^)]+)\)", re.I)
PHASE_REF = re.compile(r"^(?:phase|fase)\s+(\w+)$", re.I)
DOD_VERIFIED = re.compile(r"^\s*(?:VERIFIED|VERIFICATA)" + YES, re.I | re.M)
BASH_WRITE = re.compile(
    # commit/push/PR publish already reviewed content: only commands that change files count
    r"\bgit\s+(?:merge|apply|am|restore|cherry-pick|revert)\b|\bgit\s+checkout\s+--(?=\s|$)|\brsync\b|\bscp\b"
    r"|\b(?:sed|perl)\s+(?:-\S*\s+)*-i|\btee\b|\b(?:cp|mv|rm|patch|install|truncate|ln)\s|\bartisan\s+make:"
    r"|(?<![0-9&<])>>?\s*(?!/dev/null|&)\S")
TEMPORARY = re.compile(r"/tmp/|/jobs/[^/]+/tmp|\$CLAUDE_JOB_DIR|\$TMPDIR|mktemp")
DEFAULT_REVIEWER = "codex exec"
WRAPPER = "autopilot-review"
# run bookkeeping, not work to review: memory, scratch files, markers, DoDs, blockers and assumptions
IGNORED = ("/memory/", "/scratchpad/", "/.claude/", ".autopilot", "/dod/", "/decisions.md", "/assumptions.md")



def reviewer_command(cwd):
    """The reviewer command: AUTOPILOT_REVIEWER, else "reviewer" in .autopilot.json, else `codex exec`."""
    cmd = os.environ.get("AUTOPILOT_REVIEWER", "").strip()
    if not cmd:
        try:
            with open(os.path.join(cwd, ".autopilot.json")) as f:
                cmd = str(json.load(f).get("reviewer", "")).strip()
        except Exception:
            cmd = ""
    return cmd or DEFAULT_REVIEWER


READERS = ("cat", "tail", "head", "less", "more", "bat")
REVIEW_FILE = re.compile(r"(?:^|/)(?:review|codex)[-_][\w.-]*\.(?:md|txt|log|out)$")
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def reviewer_programs(reviewer):
    """Program names that run a review: the configured reviewer's, the wrapper, and codex for compatibility."""
    words = reviewer.split()
    names = {WRAPPER, "codex"}
    if words:
        names.add(os.path.basename(words[0]))
    return names


def segments(cmd):
    """The simple commands of a shell line, in order: split on && || ; | and newlines outside quotes."""
    out, cur, quote, i, cmd = [], [], None, 0, cmd or ""
    while i < len(cmd):
        c = cmd[i]
        if quote:
            if c == "\\" and quote == '"' and i + 1 < len(cmd):
                cur.append(cmd[i:i + 2])
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c in ";|\n" or cmd.startswith("&&", i):
            out.append("".join(cur))
            cur = []
            i += 2 if cmd.startswith(("&&", "||"), i) else 1
            continue
        cur.append(c)
        i += 1
    out.append("".join(cur))
    return [p.strip() for p in out if p.strip()]


def program(segment):
    """basename of the program a simple command runs, skipping leading VAR=value assignments."""
    for w in segment.split():
        if not ENV_ASSIGNMENT.match(w):
            return os.path.basename(w.strip("\"'"))
    return ""


def review_files(segment):
    """Review output files named in a segment (arguments or redirections)."""
    words = [w.strip("\"'") for w in re.split(r"[\s<>]+", segment)]
    return [os.path.basename(w) for w in words if REVIEW_FILE.search(w)]


def wrapper_name(segment):
    """The <name> argument of `autopilot-review [-r N] [-m TEXT] <name> <files...>`, skipping options."""
    try:
        words = shlex.split(segment)
    except ValueError:
        words = segment.split()
    rest = next((words[i + 1:] for i, w in enumerate(words) if os.path.basename(w) == WRAPPER), [])
    skip = False
    for w in rest:
        if skip:
            skip = False
        elif w in ("-r", "--round", "-m", "--message"):
            skip = True
        elif not w.startswith("-"):
            return w
    return None


def how_to_review(reviewer):
    return (
        f"in the FOREGROUND, never in the background (Bash with timeout 600000): `{reviewer} \"<instructions>\" < /dev/null > "
        "<temporary directory written out>/review-<name>.md 2>&1` (or `autopilot-review [-r <round>] [-m \"<what to "
        "check>\"] <name> <files...>`, which prints the result), then `tail` "
        "that file in the same turn; write the "
        "instructions out in full; do not write the expected verdict literally in the instructions but ask the reviewer to "
        "end with one line in the form APPROVED colon followed by yes or no; tell the reviewer that in round 1 it reports "
        "only real problems against the plan and that from round 2 it checks only the fixes, with no new ideas or "
        "improvements; improvements are not implemented, they are noted as proposals for the user")


MEDIATION = (f"after {REVIEW_ROUNDS} rounds with APPROVED: no do not stop and do not ask the user: mediate with the "
             "reviewer (finding by finding: accepted, rejected with a reason, compromise), look for a middle ground "
             "reasonable for both and record the result with a line `MEDIATED: yes` in a command output or in the DoD.")


def read_transcript(path):
    events = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    events.append(json.loads(line))
                except Exception:
                    events.append({})
    except Exception:
        pass
    return events


def blocks(e):
    c = e.get("message", {}).get("content")
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def last_text(events):
    text = ""
    for e in events:
        if e.get("type") == "assistant":
            t = " ".join(b.get("text", "") for b in blocks(e) if b.get("type") == "text").strip()
            if t:
                text = t
    return text


def result_text(b):
    c = b.get("content")
    if isinstance(c, list):
        return " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return str(c or "")


def event_hashes(events):
    return [hashlib.sha1(json.dumps(e, sort_keys=True).encode()).hexdigest() for e in events]


def locate(events, tail):
    """Index just after the last place where `tail` (event hashes) occurs in events, or None."""
    if not tail:
        return None
    hashes = event_hashes(events)
    for i in range(len(hashes), len(tail) - 1, -1):
        if hashes[i - len(tail):i] == tail:
            return i
    return None


def fingerprint(events, line, head=3):
    """Identifies the transcript: its first `head` events, the cursor and the last events before it. `head` is
    stored with the fingerprint, so events appended later never change it."""
    seen = events[:head] + events[max(0, line - 3):line]
    return hashlib.sha1((str(line) + json.dumps(seen, sort_keys=True)).encode()).hexdigest()


def new_verdict(events):
    """True when a tool result in these events carries a reviewer verdict (a review result is progress)."""
    return any(b.get("type") == "tool_result" and VERDICT.search(result_text(b))
               for e in events if e.get("type") == "user" for b in blocks(e))


def writes_from_shell(cmd, reviewer=DEFAULT_REVIEWER):
    """True if a Bash command changes project files (heuristic: temporary targets and review runs excluded)."""
    runs = reviewer_programs(reviewer)
    return any(BASH_WRITE.search(p) and program(p) not in runs and not TEMPORARY.search(target(p))
               for p in segments(cmd))


# every output redirection, with or without a file descriptor (`>`, `>>`, `1>`, `2>>`, `&>`, `>|`), not `>&2`
REDIRECTION = re.compile(r"\d*>>?\|?\s*(?!&)([^\s<>|&;]+)")


def bookkeeping(segment):
    """True when the segment's only writes are redirections into run bookkeeping (decisions.md, assumptions.md...)
    or /dev/null, and at least one goes into bookkeeping."""
    targets = REDIRECTION.findall(segment)
    if not any(any(x in "/" + t for x in IGNORED) for t in targets):
        return False
    if not all(t == "/dev/null" or any(x in "/" + t for x in IGNORED) for t in targets):
        return False
    return not BASH_WRITE.search(REDIRECTION.sub("", segment))


def target(part):
    """What gets written: the file after the last redirection, otherwise the last argument
    (cp/mv/rsync/scp/sed -i/tee/...); for rm and git the whole part. Only the target counts:
    `rsync /tmp/x app/x` writes into the project even if the source is temporary."""
    redirection = re.findall(r"(?<![0-9&<])>>?\s*(\S+)", part)
    if redirection:
        return redirection[-1]
    words = part.split()
    if words and words[0] in ("rm", "git", "truncate"):
        return part
    return words[-1] if words else part


def review_status(events, plan="", reviewer=DEFAULT_REVIEWER, start=(False, 0), skip=frozenset(), verdicts_out=None):
    """(pending_changes, no_rounds): a change stays pending until a later review reports APPROVED: yes, or
    MEDIATED: yes after at least REVIEW_ROUNDS rounds with APPROVED: no.

    A review is a command segment that runs the reviewer (its program, `autopilot-review` or codex) or reads a review
    output file (`review-<name>.md`). A run that writes its output to a file arms that file; reading it counts once,
    so re-reading the same output is not a new round, while every new run is. A file never seen being written counts
    on its first read (e.g. after a context compaction). A write after the review in the same command stays pending."""
    runs = reviewer_programs(reviewer)
    (pending, no), armed, counted, verdict_ids = start, set(), set(), {}
    for e in events:
        for b in blocks(e):
            kind = b.get("type")
            if e.get("type") == "assistant" and kind == "tool_use":
                name, inp = b.get("name", ""), b.get("input") or {}
                if name in ("Edit", "Write", "NotebookEdit"):
                    p = inp.get("file_path") or inp.get("notebook_path") or ""
                    # ticking the plan's boxes is not work to review
                    if not any(x in p for x in IGNORED) and not (plan and os.path.abspath(p) == plan):
                        pending = True
                elif name == "Bash":
                    counts, write_before, write_after = False, False, False
                    for seg in segments(inp.get("command", "")):
                        prog = program(seg)
                        if prog in runs:
                            files = review_files(seg)
                            armed.update(files)
                            counts = counts or not files  # without an output file the verdict is in this result
                            name_arg = wrapper_name(seg) if prog == WRAPPER and not files else None
                            if name_arg:
                                # the wrapper prints the verdict and saves it as review-<name>.md: reading it is a re-read
                                f = f"review-{name_arg}.md"
                                armed.discard(f)
                                counted.add(f)
                        elif prog in READERS and review_files(seg):
                            for f in review_files(seg):
                                if f in armed or f not in counted:
                                    counts = True
                                armed.discard(f)
                                counted.add(f)
                        elif BASH_WRITE.search(seg) and not TEMPORARY.search(target(seg)) and not bookkeeping(seg):
                            if counts:
                                write_after = True
                            else:
                                write_before = True
                    if write_before and not counts:
                        pending = True
                    if counts:
                        verdict_ids[b.get("id")] = write_after
            elif (e.get("type") == "user" and kind == "tool_result" and b.get("tool_use_id") in verdict_ids
                  and b.get("tool_use_id") not in skip):
                # only the last verdict counts: the reviewer echoes the question (which may quote "APPROVED: yes")
                verdicts = VERDICT.findall(result_text(b))
                t = verdicts[-1] if verdicts else ""
                if t and verdicts_out is not None:
                    verdicts_out.append(b.get("tool_use_id"))
                if APPROVED_YES.search(t):
                    pending, no = False, 0
                elif MEDIATED_YES.search(t) and no >= REVIEW_ROUNDS:
                    pending, no = False, 0
                elif APPROVED_NO.search(t):
                    no += 1
                if verdict_ids[b.get("tool_use_id")]:
                    pending = True  # written after the review in the same command
    return pending, no


def plan_phases(text):
    """[(phase, [open], closed)] in plan order; without phase headings: one phase 'single'."""
    phases, current = {}, None
    numbered = any(PHASE.match(r) for r in text.splitlines())
    order = []
    for line in text.splitlines():
        m = PHASE.match(line)
        if m:
            current = m.group(1)
            continue
        c = BOX.match(line)
        if not c:
            continue
        key = current if numbered else "single"
        if key is None:
            continue  # summary boxes before the phase sections do not count
        if key not in phases:
            phases[key] = ([], 0)
            order.append(key)
        open_boxes, closed = phases[key]
        if c.group(1) == " ":
            open_boxes.append(c.group(2).strip())
        else:
            closed += 1
        phases[key] = (open_boxes, closed)
    return [(k, phases[k][0], phases[k][1]) for k in order]


def max_idle():
    try:
        return min(7, max(1, int(os.environ.get("AUTOPILOT_MAX_IDLE", ""))))  # 7: below Claude Code's own 8
    except ValueError:
        return MAX_IDLE


def summary_written(last, blocked):
    """The final summary: `BLOCKED:` lines that together name every recorded blocker."""
    summary = "\n".join(line.lower() for line in last.splitlines()
                        if re.match(r"\s*(?:BLOCKED|BLOCCATO)\s*:", line, re.I))
    return bool(summary) and all(k in summary for k in blocked)


def blockers(text):
    """Keys of the blocked boxes: `BLOCKED: <box text or prefix> — <reason>` lines in decisions.md."""
    return [k.strip().lower() for k in BLOCKER.findall(text or "")]


def available(phases, blocked):
    """{(phase, box)} of the open boxes that can be worked on now. A box is unavailable when it is blocked, or when
    its `(after: X)` names an open box (by text or prefix) or a phase with open boxes; the open referenced box may
    itself be unavailable, so dependencies propagate."""
    open_all = [(phase, box) for phase, boxes, _ in phases for box in boxes]
    open_phases = {phase for phase, boxes, _ in phases if boxes}

    def waits_on(box):
        for ref in (r.strip().lower() for m in AFTER.findall(box) for r in m.split(",")):
            m = PHASE_REF.match(ref)
            if m and m.group(1) in open_phases:
                return True
            if not m and any(other.lower().startswith(ref) for _, other in open_all if other != box):
                return True
        return False

    return {(phase, box) for phase, box in open_all
            if not any(box.lower().startswith(k) for k in blocked) and not waits_on(box)}


def write_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, path)


def read(p):
    try:
        with open(p) as f:
            return f.read()
    except Exception:
        return ""


def read_marker(path):
    """(plan, owner) from `.autopilot`: the plan path on the first line, `session: <id>` on a later line."""
    lines = [l.strip() for l in read(path).splitlines() if l.strip()]
    plan = lines[0] if lines else ""
    owner = next((l.split(":", 1)[1].strip() for l in lines[1:] if l.lower().startswith("session:")), None)
    if owner and owner.startswith("${"):
        owner = None  # the skill's placeholder was not substituted: the first session that stops adopts the run
    return plan, owner or None


def claim_owner(marker, session):
    """The owning session of the run: the first one to claim `.autopilot.owner` wins, atomically. The claim is written
    to a unique temporary file and hard-linked into place, so no reader ever sees a half-written owner and two
    concurrent claims cannot both succeed."""
    owner_path = marker + ".owner"
    tmp = f"{owner_path}.{os.getpid()}.{session[:40].replace(os.sep, '_')}.tmp"
    try:
        with open(tmp, "w") as f:
            f.write(session + "\n")
        try:
            os.link(tmp, owner_path)
        except FileExistsError:
            pass
    except OSError:
        pass
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return read(owner_path).strip() or None


def decide(data, cwd):
    """Return the dict to print (block) or None (let it stop). Updates the state on disk."""
    marker = os.path.join(cwd, ".autopilot")
    if not os.path.isfile(marker):
        return None
    plan, owner = read_marker(marker)
    if not plan:
        return None
    session = data.get("session_id", "")
    if owner is None and session:
        owner = claim_owner(marker, session)  # the first session that stops adopts the run
    if owner != session:
        return None  # another session's run: never block it, never touch its state
    plan = plan if os.path.isabs(plan) else os.path.join(cwd, plan)
    dod_dir = os.path.join(os.path.dirname(plan), "dod")
    state_path = marker + ".state"
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}
    if state.get("plan") != plan or state.get("session") != session:
        state = {"plan": plan, "session": session, "rounds": 0, "signature": None, "idle": 0, "line": 0}

    events = read_transcript(data.get("transcript_path", ""))
    last = data.get("last_assistant_message") or last_text(events)
    if not isinstance(last, str):
        last = json.dumps(last)
    last = last or ""

    reviewer = reviewer_command(cwd)
    HOW_TO_REVIEW = how_to_review(reviewer)
    line = state.get("line", 0)
    rescan = (len(events) < state.get("length", 0) or line > len(events)
              or ("fingerprint" in state and fingerprint(events, line, state.get("head", 3)) != state["fingerprint"]))
    if rescan:
        line = 0  # the transcript was shortened or replaced (compaction, new file): re-scan it all
    if state.get("seen", 0) > len(events):
        state["seen"] = 0
    base = state.get("base", [False, 0])  # review state at the cursor, carried into the scan
    skip = frozenset(state.get("skip", []))  # verdicts already inside `base`, never counted again
    if rescan:
        # resume from the old cursor if its events are still there, else from the start; either way start from the
        # saved totals, so changes recorded as unreviewed stay pending even if their events were lost, and their
        # rounds keep counting; verdicts already counted (by tool call id) are not counted again
        found = locate(events, state.get("tail", []))
        line = found if found is not None else 0
        base = [state.get("pending", False), state.get("no_rounds", 0)]
        skip = frozenset(state.get("counted", []))
    counted = []
    pending, no_rounds = review_status(events[line:], os.path.abspath(plan), reviewer, start=tuple(base), skip=skip,
                                       verdicts_out=counted)
    counted = sorted(set(counted) | skip)
    if not pending:
        line, base, counted, skip = len(events), [False, 0], [], frozenset()  # cursor moves only after approval
    head = min(3, len(events))
    state.update(pending=pending, no_rounds=no_rounds, line=line, base=base, head=head, counted=counted,
                 skip=sorted(skip),
                 tail=event_hashes(events[max(0, line - 3):line]),
                 fingerprint=fingerprint(events, line, head), length=len(events))
    state["rounds"] += 1

    text = read(plan) if os.path.isfile(plan) else None
    phases = plan_phases(text) if text is not None else None

    decisions = os.path.join(os.path.dirname(plan), "decisions.md")
    decisions_rel = os.path.relpath(decisions, cwd)
    blocked = blockers(read(decisions))
    # background work (CI watch, monitor, scheduled wakeup) resumes the run with a notification when it ends
    waiting = bool(data.get("background_tasks") or data.get("session_crons"))
    # boxes declared WAITING are remembered until the background work is gone
    waiting_on = sorted(set(state.get("waiting", [])) | {k.strip().lower() for k in WAITING.findall(last)}) \
        if waiting else []
    state["waiting"] = waiting_on
    task, finished, stuck = None, False, False
    if phases is not None:
        ready = available(phases, blocked + waiting_on)
        for phase, open_boxes, closed in phases:
            dod = os.path.join(dod_dir, f"phase-{phase}.md")
            dod_rel = os.path.relpath(dod, cwd)
            if not open_boxes:
                if not DOD_VERIFIED.search(read(dod)):
                    task = (f"phase {phase}: every box is ticked, the final check is missing. Check ALL the criteria in "
                            f"{dod_rel} (tests, behaviour, security) with the reviewer ({HOW_TO_REVIEW}) and, if they hold, "
                            "add the line `VERIFIED: yes` to the DoD. If a criterion does not hold, reopen the boxes needed.")
                    break
                continue
            workable = [b for b in open_boxes if (phase, b) in ready]
            if not DOD_OK.search(read(dod)):
                task = (f"phase {phase}: before development the Definition of Done is needed in {dod_rel}. Derive it from "
                        "the criteria already in the plan (requirements, checks, success criteria, validation document) "
                        "without rewriting them from scratch: verifiable criteria, tests to pass, what is NOT part of the "
                        f"phase. Discuss it with the reviewer ({HOW_TO_REVIEW}) and write the line `APPROVED: yes` or "
                        "`MEDIATED: yes` in the DoD.")
            elif not workable:
                continue  # every open box here is blocked or waits on one: move on, the phase stays incomplete
            else:
                task = (f"phase {phase}, next item: \"{workable[0][:200]}\". Implement it, run the tests, have the "
                        f"reviewer check it ({HOW_TO_REVIEW}) and apply the findings, tick the box ([x]) and commit on the "
                        f"work branch. The done criteria are those in {dod_rel}.")
            break
        else:
            finished = not any(boxes for _, boxes, _ in phases)
            stuck = not finished

    if finished and not pending:
        for p in (marker, state_path):
            if os.path.exists(p):
                os.remove(p)
        if os.path.exists(marker + ".owner"):
            os.remove(marker + ".owner")
        return None  # plan finished and verified: the last reply must already be the final report

    dods = "".join(read(os.path.join(dod_dir, f)) for f in sorted(os.listdir(dod_dir))) if os.path.isdir(dod_dir) else ""
    # a new review round is progress too (mediation must not trigger as "idle")
    # progress: a box ticked, a DoD or review result, a blocker recorded
    signature = hashlib.sha1(((text or "") + "\0" + dods + "\0" + read(decisions)
                              + f"\0{pending}\0{no_rounds}").encode()).hexdigest()
    reviewed = new_verdict(events[state.get("seen", 0):])
    state["seen"] = len(events)
    idle = phases is None or (signature == state.get("signature") and not reviewed)
    state["idle"] = 0 if waiting else (state["idle"] + 1 if idle else 0)  # waiting is not idling
    state["signature"] = signature
    write_state(state_path, state)

    if phases is None and STOP_OK.search(last):
        return None
    if phases is None:
        return {"decision": "block", "reason": f"AUTOPILOT: plan not readable ({plan}). Fix the path in .autopilot "
                "or write `BLOCKED: plan not found` and stop."}

    review = ""
    if pending:
        review = ("FIRST of all: there are changes not yet approved by the reviewer (`APPROVED: yes` is needed in the "
                  "output). " + (MEDIATION if no_rounds >= REVIEW_ROUNDS else
                                 f"Have the work just done checked ({HOW_TO_REVIEW}) and apply the valid findings; rounds "
                                 f"with APPROVED: no so far: {no_rounds}/{REVIEW_ROUNDS}; " + MEDIATION) + " ")
    if finished:
        task = "every phase is closed and verified: after the review, prepare the final report."
    if stuck and waiting and not pending:
        return None  # only waits are left: the background task's notification resumes the run
    if state["idle"] >= max_idle():
        # a runaway loop: only now may the run end, and only with the same final summary as an intentional stop
        if summary_written(last, blocked):
            return None
        review = ""
        stuck = False
        task = (f"{state['idle']} stops in a row without progress. Record the current box in {decisions_rel} as "
                "`BLOCKED: <box text> \u2014 <what is needed>`, then write the final summary: one line starting with "
                f"`BLOCKED:` followed by every pending item recorded in {decisions_rel}; then stop.")
    elif state["idle"] >= NO_PROGRESS:
        review += (f"No progress in the last {state['idle']} stops. If the current box cannot be finished, record it in "
                   f"{decisions_rel} as `BLOCKED: <box text> \u2014 <what is needed>` and move to the next independent "
                   "box. ")
    if stuck:
        if not pending and summary_written(last, blocked):
            return None  # nothing independent is left and the final summary is written: the state stays for resuming
        task = (f"no independent box is left: every open box is blocked or waits on a blocked one ({decisions_rel}). "
                "Write the final summary: one line starting with `BLOCKED:` followed by every pending item recorded "
                f"in {decisions_rel}, each with what is needed from the user; then stop.")
    elif STOP_OK.search(last):
        review += (f"Your last reply has a stop line, but independent work is left: record the item in {decisions_rel} "
                   "as `BLOCKED: <box text> — <what is needed>` (one line per item), leave its box open and continue "
                   "with the next independent box. ")

    return {
        "decision": "block",
        "reason": (
            f"AUTOPILOT (stop {state['rounds']}, without progress {state['idle']}/{max_idle()}): {review}{task} Do not stop and do not ask for confirmation "
            "for reversible actions. Do not ask the user questions: decide what the plan leaves open and record it in "
            f"{os.path.relpath(os.path.join(os.path.dirname(plan), 'assumptions.md'), cwd)}. Keep replies short. An action that needs the user's "
            "authorisation (spending, destructive or production actions, publishing, denied permissions or missing "
            "access) does not stop the run: record it in "
            f"{decisions_rel} as `BLOCKED: <box text> — <what is needed>` and move to the next box that does not "
            "depend on it."
        ),
    }


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    result = decide(data, data.get("cwd") or os.getcwd())
    if result:
        print(json.dumps(result))
    sys.exit(0)
