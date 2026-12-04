#!/usr/bin/env python3
"""v2 enforcement hook: one entry point for UserPromptSubmit, PreToolUse and Stop.

    python se_hook.py <user-prompt-submit|pre-tool-use|stop>      (hook JSON on stdin)

State and approvals live in the project (the hook is the only writer):
    .se/state.json        current run (schema 1)
    .se/approvals.log     append-only JSON lines (run_created, approved, archived)
    .se/archive/<run_id>/ archived runs

Hook formats used (https://code.claude.com/docs/en/hooks.md, fetched 2026-10-30; line numbers are
those of the raw .md file of that date):
  * UserPromptSubmit input has `prompt` (1492-1506); output: `decision:"block"` + `reason` shown to the
    user (1522-1527), `hookSpecificOutput.additionalContext` added to Claude's context (1528, 1535-1544);
    exit 2 also blocks (exit-code table, 993). `systemMessage` is a universal "warning shown to the user" (1068).
  * PreToolUse input has tool_name, tool_input, tool_use_id (1752); for file tools `file_path` is absolute and
    uses backslashes on Windows (1766-1771). Decision: `hookSpecificOutput.permissionDecision` deny|allow with
    `permissionDecisionReason` (shown to Claude on deny) and `updatedInput` (replaces the whole input object)
    (1955-1976). Agent tool_input fields: prompt, description, subagent_type, model (1903-1911).
  * Stop input has `last_assistant_message` and `stop_hook_active` (2744-2748); block with
    `decision:"block"` + `reason` (2806-2823).
  * Debug: `claude --debug hooks --debug-file <path>` (facts file section 5f).
Python 3.8+, standard library only.
"""
import datetime
import errno
import hashlib
import itertools
import json
import os
import re
import subprocess
import sys
import time
import uuid

SCHEMA = 1
LANES = {
    "fast": ["G0"],
    "standard": ["G0", "G1", "G2", "G4"],
    "controlled": ["G0", "G1", "G2", "G3", "G4", "G5"],
}
PRE_CODE = {
    "fast": ["G0"],
    "standard": ["G0", "G1", "G2"],
    "controlled": ["G0", "G1", "G2", "G3"],
}
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
SHELL_TOOLS = ("Bash", "PowerShell")
AGENT_TOOLS = ("Agent", "Task")
DOC_FILES = ("agents.md", "claude.md", "claude.local.md")
TTL_SECONDS = 7 * 24 * 3600
TMP_SUBDIR = "tmp"
SE_GITIGNORE_LINE = "tmp/"
MAX_STOP_BLOCKS = 2
# Transient file locks (antivirus scanners, another hook process, indexers): every file operation on .se/ is retried
# with doubling backoff until RETRY_BUDGET_S of sleeping has been spent, then the OSError propagates.
RETRY_BUDGET_S = 2.0
RETRY_FIRST_DELAY_S = 0.01
RETRY_MAX_DELAY_S = 0.25
TRANSIENT_WINERRORS = (5, 32, 33)      # access denied, sharing violation, lock violation
# On top of the per-operation budget, all retries of one hook invocation share one deadline, so a hook that keeps hitting
# locks answers (block / deny) well inside Claude Code's hook timeout instead of being cancelled.
INVOCATION_DEADLINE_S = 10.0

STATUS_TOKENS = ("DONE_VERIFIED", "CONDITIONAL_PASS", "REPLAN_REQUIRED", "REQUIREMENT_AMBIGUOUS",
                 "SECURITY_BLOCKED", "ENVIRONMENT_UNAVAILABLE", "NEEDS_HUMAN")
EVIDENCE_FIELDS = ("Command or procedure", "Result", "Pass or fail", "Evidence location", "Remaining risk")

APPROVE_RE = re.compile(r"/se approve (G[0-5])(?: (fast|standard|controlled))?")
APPROVE_ATTEMPT_RE = re.compile(r"/se\s+approve\b", re.IGNORECASE)
ARCHIVE_ATTEMPT_RE = re.compile(r"/se\s+archive\b", re.IGNORECASE)
MAINTAIN_RE = re.compile(r"/se maintain (.+)", re.DOTALL)
REQUEST_RE = re.compile(r"/se (.+)", re.DOTALL)


# --------------------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------------------
def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tmp_dir(project):
    """Hook-owned scratch files live inside the governed project, never in the system temp directory."""
    return se_path(project, TMP_SUBDIR)


def is_governed(project):
    return os.path.exists(se_path(project, "state.json"))


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def project_dir(data):
    return os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()


def se_path(project, *parts):
    return os.path.join(project, ".se", *parts)


_sleep = time.sleep                    # tests replace this so retry loops run instantly
_now = time.monotonic                  # tests replace this to drive the invocation deadline
_deadline = [None]                     # monotonic time at which this invocation stops retrying; None = no limit
_TMP_SEQ = itertools.count(1)


class StoreError(Exception):
    """A recording operation could not be completed. str() is the message shown to the user in a block."""


class DeadlineExceeded(OSError):
    """The per-invocation retry deadline is used up; never retried, so every caller unwinds at once."""


def start_invocation():
    _deadline[0] = _now() + INVOCATION_DEADLINE_S


def _deadline_error(exc):
    return DeadlineExceeded(errno.EBUSY, "still locked after the %d s retry deadline of this hook call" % INVOCATION_DEADLINE_S)


def is_transient(exc):
    return isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in TRANSIENT_WINERRORS


def retry_io(op):
    """Run op(); retry a transient OSError with short backoff (total sleep <= RETRY_BUDGET_S), then re-raise it.
    Any other OSError is raised at once. All retries of one invocation also share INVOCATION_DEADLINE_S: once it is
    used up the next transient failure raises DeadlineExceeded instead of sleeping."""
    waited, delay = 0.0, RETRY_FIRST_DELAY_S
    while True:
        try:
            return op()
        except DeadlineExceeded:
            raise
        except OSError as exc:
            if not is_transient(exc) or waited >= RETRY_BUDGET_S:
                raise
            remaining = None if _deadline[0] is None else _deadline[0] - _now()
            if remaining is not None and remaining <= 0:
                raise _deadline_error(exc) from exc
            pause = min(delay, RETRY_BUDGET_S - waited)
            if remaining is not None:
                pause = min(pause, remaining)
            _sleep(pause)
            waited += pause
            delay = min(delay * 2, RETRY_MAX_DELAY_S)


def read_text(path):
    def op():
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    return retry_io(op)


def read_bytes(path):
    def op():
        with open(path, "rb") as fh:
            return fh.read()
    return retry_io(op)


def write_text(path, text):
    """Plain (non-atomic) overwrite with retry, for hook-owned scratch files under .se/tmp."""
    def op():
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    retry_io(op)


def remove_quiet(path):
    """Delete a file with retry; True when it is gone. Never raises."""
    try:
        retry_io(lambda: os.remove(path))
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def write_bytes_atomic(path, data):
    """Write to a unique temp file beside path, then os.replace it over path. On failure the temp file this call created is removed."""
    retry_io(lambda: os.makedirs(os.path.dirname(path), exist_ok=True))
    tmp = "%s.tmp-%d-%d" % (path, os.getpid(), next(_TMP_SEQ))

    def put():
        with open(tmp, "wb") as fh:
            fh.write(data)
    try:
        retry_io(put)
        retry_io(lambda: os.replace(tmp, path))
    except BaseException:
        remove_quiet(tmp)
        raise


def write_json_atomic(path, obj):
    write_bytes_atomic(path, (json.dumps(obj, indent=2) + "\n").encode("utf-8"))


def file_size(path):
    """Size in bytes, or None when the file does not exist."""
    try:
        return retry_io(lambda: os.path.getsize(path))
    except FileNotFoundError:
        return None


def truncate_file(path, size):
    """Restore a file to `size` bytes (None: it did not exist, so delete it). Retried; raises OSError on failure."""
    if size is None:
        if not remove_quiet(path):
            raise PermissionError("cannot delete %s" % path)
        return

    def op():
        with open(path, "r+b") as fh:
            fh.truncate(size)
    retry_io(op)


def append_line(path, obj, retry=True):
    """Append one JSON line. With retry, a failed attempt is truncated back to the original size before the next attempt,
    so a retry can never leave a duplicated or partial line. retry=False is a single plain append (debug log only)."""
    line = json.dumps(obj, sort_keys=True) + "\n"

    def append_once():
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)

    if not retry:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        append_once()
        return
    retry_io(lambda: os.makedirs(os.path.dirname(path), exist_ok=True))
    size = file_size(path)

    def attempt():
        try:
            append_once()
        except OSError:
            try:
                if file_size(path) != size:
                    truncate_file(path, size)
            except OSError:
                pass
            raise
    retry_io(attempt)


def safe_name(text):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(text or "nosession"))[:80]


def rel_path(project, path):
    """Project-relative path with forward slashes, or None when the path is outside the project."""
    if not path:
        return None
    try:
        # realpath expands Windows 8.3 short names and symlinks, so JETNIP~1-style spellings of a
        # protected path still resolve to the same project-relative path.
        absolute = os.path.realpath(path if os.path.isabs(path) else os.path.join(project, path))
        proj = os.path.realpath(project)
        if os.path.normcase(os.path.commonpath([absolute, proj])) != os.path.normcase(proj):
            return None
        rel = os.path.relpath(absolute, proj)
    except ValueError:
        return None
    return rel.replace("\\", "/")


# --------------------------------------------------------------------------------------
# state, approvals, replay
# --------------------------------------------------------------------------------------
def read_state(project, raise_io=False):
    """(exists, state). A state file that exists but is not a valid object returns (True, None). An OSError while reading
    it also returns (True, None), unless raise_io is set: then the OSError is raised (Stop needs to tell "locked" from
    "corrupt")."""
    path = se_path(project, "state.json")
    if not os.path.exists(path):
        return False, None
    try:
        state = json.loads(read_text(path))
    except DeadlineExceeded:
        raise
    except OSError:
        if raise_io:
            raise
        return True, None
    except (ValueError, RecursionError):
        return True, None
    if not isinstance(state, dict) or not isinstance(state.get("gates_passed"), dict):
        return True, None
    if state.get("lane") is not None and not isinstance(state.get("lane"), str):
        return True, None               # an unhashable lane would crash every lane lookup
    return True, state


def log_event(project, event, state, data, prompt, **extra):
    rec = {"at": now_iso(), "event": event, "run_id": state.get("run_id"),
           "prompt_id": data.get("prompt_id") or "", "session_id": data.get("session_id") or "",
           "prompt_sha256": sha256(prompt)}
    rec.update(extra)
    append_line(se_path(project, "approvals.log"), rec)


def read_log(project):
    """(records, bad_line_count)."""
    path = se_path(project, "approvals.log")
    records, bad = [], 0
    if not os.path.exists(path):
        return records, bad
    # Split on "\n" only (read_text already turns "\r\n" into "\n"): str.splitlines() would also break a line at
    # \x0b, \x0c, \x1c-\x1e, \x85, \u2028 and \u2029 and change what counts as an unreadable line.
    for line in read_text(path).split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
            if not isinstance(rec, dict):
                raise ValueError("not an object")
            records.append(rec)
        except (ValueError, RecursionError):
            bad += 1
    return records, bad


def replay(project, run_id):
    """Rebuild the expected run from approvals.log: (created, archived, lane, {gate: prompt_id}, bad_lines)."""
    records, bad = read_log(project)
    created = archived = False
    lane, gates = None, {}
    for rec in records:
        if rec.get("run_id") != run_id:
            continue
        event = rec.get("event")
        if event == "run_created":
            created = True
        elif event == "approved":
            gates[rec.get("gate")] = rec.get("prompt_id")
            if rec.get("gate") == "G0":
                lane = rec.get("lane")
        elif event == "archived":
            archived = True
    return created, archived, lane, gates, bad


def tamper_message(project, state):
    """None when state.json agrees with approvals.log, else a message for the user."""
    created, archived, lane, gates, bad = replay(project, state.get("run_id"))
    problems = []
    if bad:
        problems.append("approvals.log has %d unreadable line(s)" % bad)
    if not created:
        problems.append("approvals.log has no run_created entry for run %s" % state.get("run_id"))
    if archived:
        problems.append("run %s was archived in approvals.log but state.json is active" % state.get("run_id"))
    if state.get("lane") != lane:
        problems.append("lane is %r in state.json but %r in approvals.log" % (state.get("lane"), lane))
    state_gates = {g: (v or {}).get("prompt_id") if isinstance(v, dict) else None
                   for g, v in state.get("gates_passed", {}).items()}
    if set(state_gates) != set(gates):
        problems.append("gates passed are %s in state.json but %s in approvals.log" % (
            sorted(state_gates), sorted(gates)))
    else:
        for g in state_gates:
            if state_gates[g] != gates[g]:
                problems.append("gate %s was approved by a different prompt than approvals.log records" % g)
    if not problems:
        return None
    return ("state.json and approvals.log disagree (%s). The gate state cannot be trusted, so code edits are "
            "blocked. The user must investigate .se/approvals.log and .se/state.json before continuing." %
            "; ".join(problems))


def next_gate(state):
    lane = state.get("lane")
    if lane not in LANES:
        return "G0"
    for gate in LANES[lane]:
        if gate not in state["gates_passed"]:
            return gate
    return None


def missing_precode_gate(state):
    """First pre-code gate not yet passed, or None when code edits are allowed."""
    lane = state.get("lane")
    if lane not in PRE_CODE:
        return "G0"
    for gate in PRE_CODE[lane]:
        if gate not in state["gates_passed"]:
            return gate
    return None


def approve_command(gate):
    return "/se approve G0 <fast|standard|controlled>" if gate == "G0" else "/se approve %s" % gate


def context_line(state):
    lane = state.get("lane")
    passed = sorted(state["gates_passed"]) or ["none"]
    nxt = next_gate(state)
    allowed = "yes" if missing_precode_gate(state) is None else "no"
    nxt_text = ("%s (user types: %s)" % (nxt, approve_command(nxt))) if nxt else "none, all gates passed"
    return ("SE run %s (%s): lane %s; gates passed: %s; next gate: %s; code edits allowed now: %s." % (
        state.get("run_id"), state.get("mode"), lane or "not set", ", ".join(passed), nxt_text, allowed))


# --------------------------------------------------------------------------------------
# UserPromptSubmit
# --------------------------------------------------------------------------------------
def validate_approve(state, gate, lane_arg):
    """(ok, reason). reason explains a rejection to the user."""
    if state is None:
        return False, "There is no active run. Start one with: /se <your request>"
    lane = state.get("lane")
    passed = state["gates_passed"]
    if lane is not None and lane not in LANES:
        return False, "state.json holds an unknown lane %r. Investigate .se/state.json, then archive it with /se archive." % (lane,)
    if gate == "G0":
        if lane_arg is None:
            return False, "G0 selects the lane. Type: /se approve G0 <fast|standard|controlled>"
        if lane is None:
            return True, ""
        if lane_arg == lane:
            return False, "G0 is already approved with lane %s." % lane
        if any(g != "G0" for g in passed):
            return False, "The lane cannot change after a later gate has passed (passed: %s)." % ", ".join(sorted(passed))
        return True, ""
    if lane_arg is not None:
        return False, "Only G0 carries a lane. Type: /se approve %s" % gate
    if lane is None:
        return False, "Approve G0 first: /se approve G0 <fast|standard|controlled>"
    if gate not in LANES[lane]:
        return False, "%s is not a gate of the %s lane (%s)." % (gate, lane, ", ".join(LANES[lane]))
    if gate in passed:
        return False, "%s is already approved." % gate
    nxt = next_gate(state)
    if nxt is None:
        return False, "All gates of the %s lane are already approved." % lane
    if gate != nxt:
        return False, "Gates are approved in order. The next gate is %s: %s" % (nxt, approve_command(nxt))
    return True, ""


STATE_REL = ".se/state.json"
LOG_REL = ".se/approvals.log"


def store_failure(what, exc):
    """StoreError for a recording operation that failed before anything was changed."""
    why = "is locked by another process" if is_transient(exc) else "could not be written (%s)" % (exc.strerror or type(exc).__name__)
    return StoreError("Not recorded: %s %s. Nothing changed. Type the command again." % (what, why))


def partial_failure(steps):
    """StoreError when a rollback also failed. steps: [(what is left over, exact manual recovery step)]."""
    left = "; ".join(s[0] for s in steps)
    fix = " Then ".join(s[1] for s in steps)
    return StoreError("Partly recorded: %s. The automatic undo failed too, so .se/ is inconsistent and code edits stay blocked "
                      "until it is fixed. Recovery: %s Then type the command again. If the files stay locked, close any "
                      "program that has the .se folder open (editor, antivirus scan, sync client) and retry." % (left, fix))


def log_mark(project):
    """Current size of approvals.log (None when absent): the point a failed operation rolls the log back to."""
    try:
        return file_size(se_path(project, "approvals.log"))
    except OSError as exc:
        raise store_failure(LOG_REL, exc)


def log_rollback(project, mark):
    """Return approvals.log to `mark` bytes (truncate, no text editing). Raises OSError when that is not possible."""
    path = se_path(project, "approvals.log")
    try:
        unchanged = file_size(path) == mark
    except OSError:
        unchanged = False
    if not unchanged:
        truncate_file(path, mark)


def rmdir_quiet(path):
    try:
        os.rmdir(path)
    except OSError:
        pass


def new_run(project, mode, request, data, prompt):
    """Create state.json, then append run_created. Both or neither: if the append fails the new state.json is removed."""
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    state = {"schema": SCHEMA, "run_id": "%s-%s" % (stamp, uuid.uuid4().hex[:6]), "mode": mode,
             "request": request, "lane": None, "gates_passed": {}, "created_at": now_iso(), "updated_at": now_iso()}
    state_path = se_path(project, "state.json")
    se_dir_existed = os.path.isdir(se_path(project))
    require_readable_log(project)
    mark = log_mark(project)
    try:
        write_json_atomic(state_path, state)
    except OSError as exc:
        if not se_dir_existed:
            rmdir_quiet(se_path(project))
        raise store_failure(STATE_REL, exc)
    try:
        log_event(project, "run_created", state, data, prompt, mode=mode)
    except OSError as exc:
        left = []
        try:
            log_rollback(project, mark)
        except OSError:
            left.append(("the last line of .se/approvals.log may be incomplete", "Delete the last line of .se/approvals.log."))
        if not remove_quiet(state_path):
            left.append((".se/state.json has no matching run_created entry", "Delete the file .se/state.json."))
        if left:
            raise partial_failure(left)
        if not se_dir_existed:
            rmdir_quiet(se_path(project))
        raise store_failure(LOG_REL, exc)
    return state


def record_approval(project, state, gate, lane_arg, data, prompt):
    """Write the new gate into state.json, then append approved. Both or neither: if the append fails the previous
    state.json bytes are restored and the log is truncated back."""
    state_path = se_path(project, "state.json")
    try:
        previous = read_bytes(state_path)
    except OSError as exc:
        raise store_failure(STATE_REL, exc)
    require_readable_log(project)
    mark = log_mark(project)
    if gate == "G0":
        state["lane"] = lane_arg
    state["gates_passed"][gate] = {"at": now_iso(), "prompt_id": data.get("prompt_id") or ""}
    state["updated_at"] = now_iso()
    try:
        write_json_atomic(state_path, state)
    except OSError as exc:
        raise store_failure(STATE_REL, exc)
    try:
        log_event(project, "approved", state, data, prompt, gate=gate, lane=state["lane"])
    except OSError as exc:
        left = []
        try:
            log_rollback(project, mark)
        except OSError:
            left.append(("the last line of .se/approvals.log may be incomplete", "Delete the last line of .se/approvals.log."))
        try:
            write_bytes_atomic(state_path, previous)
        except OSError:
            left.append((".se/state.json records %s but .se/approvals.log does not" % gate,
                         "Type /se archive to archive the run (or delete the gate %s entry from .se/state.json)." % gate))
        if left:
            raise partial_failure(left)
        raise store_failure(LOG_REL, exc)


RUN_ID_RE = re.compile(r"[A-Za-z0-9_.-]{1,100}")


def log_unreadable(exc, verb="Not archived"):
    """StoreError for an approvals.log that exists but cannot be read as UTF-8 text."""
    return StoreError("%s: .se/approvals.log cannot be read (%s). Inspect .se/approvals.log: it may be corrupt or not "
                      "UTF-8. Fix or restore it, then type the command again. Code edits stay blocked meanwhile." %
                      (verb, getattr(exc, "reason", None) or getattr(exc, "strerror", None) or type(exc).__name__))


def require_readable_log(project, verb="Not recorded"):
    """An approval or a new run is only worth recording when approvals.log can be replayed afterwards."""
    try:
        read_log(project)
    except ValueError as exc:
        raise log_unreadable(exc, verb)
    except OSError as exc:
        raise store_failure(LOG_REL, exc)


def archive_run(project, state, data, prompt):
    """Take the log mark, write archive/<run>/approvals.jsonl, append archived, then move state.json (the commit point, last
    because it is the step most exposed to a lock). Any failure undoes the earlier steps; the run stays active and governed."""
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    state_run = state.get("run_id") if state else None
    run_id = state_run if isinstance(state_run, str) and RUN_ID_RE.fullmatch(state_run) and state_run not in (".", "..") else "corrupt-" + stamp
    archive_dir = se_path(project, "archive")
    dest = os.path.join(archive_dir, run_id)
    archive_existed, dest_existed = os.path.isdir(archive_dir), os.path.isdir(dest)
    state_path = se_path(project, "state.json")
    jsonl = os.path.join(dest, "approvals.jsonl")

    def cleanup():
        remove_quiet(jsonl)
        if not dest_existed:
            rmdir_quiet(dest)
        if not archive_existed:
            rmdir_quiet(archive_dir)

    try:
        records, _ = read_log(project)
    except ValueError as exc:           # UnicodeDecodeError: the file exists but is not UTF-8 text
        raise log_unreadable(exc)
    except OSError as exc:
        raise store_failure(LOG_REL, exc)
    mark = log_mark(project)            # before anything is created: a failure here has nothing to clean up
    text = "".join(json.dumps(rec, sort_keys=True) + "\n" for rec in records if state_run is not None and rec.get("run_id") == state_run)
    try:
        write_bytes_atomic(jsonl, text.encode("utf-8"))
    except OSError as exc:
        cleanup()
        raise store_failure(".se/archive/%s/approvals.jsonl" % run_id, exc)
    try:
        log_event(project, "archived", state or {"run_id": run_id}, data, prompt)
    except OSError as exc:
        try:
            log_rollback(project, mark)
        except OSError:
            raise partial_failure([("the last line of .se/approvals.log may be incomplete", "Delete the last line of .se/approvals.log.")])
        cleanup()
        raise store_failure(LOG_REL, exc)
    try:
        retry_io(lambda: os.replace(state_path, os.path.join(dest, "state.json")))
    except OSError as exc:
        try:
            log_rollback(project, mark)
        except OSError:
            raise partial_failure([(".se/approvals.log says run %s is archived but .se/state.json is still active" % run_id,
                                    "Delete the last line of .se/approvals.log.")])
        cleanup()
        raise store_failure(STATE_REL, exc)
    return run_id


def block(reason):
    return {"decision": "block", "reason": reason}


def add_context(text):
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}


def git_status(project):
    """Lines of `git status --porcelain`, or None when git is unavailable or this is not a repository."""
    try:
        # --untracked-files=all lists every untracked file; without it a new file inside an already
        # untracked directory ("?? src/") would not change the snapshot and a Stop check would miss it.
        proc = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=project, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return [ln for ln in proc.stdout.splitlines() if ln.strip()]


def baseline_path(project, session_id):
    return os.path.join(tmp_dir(project), "%s-baseline.json" % safe_name(session_id))


def blocks_path(project, session_id):
    return os.path.join(tmp_dir(project), "%s-blocks.txt" % safe_name(session_id))


def ensure_tmp(project):
    """Create .se/tmp and make sure the hook-owned .se/.gitignore ignores it (the project's own .gitignore is not touched)."""
    retry_io(lambda: os.makedirs(tmp_dir(project), exist_ok=True))
    gi = se_path(project, ".gitignore")
    try:
        lines = read_text(gi).splitlines()
    except (OSError, ValueError):       # unreadable or not UTF-8: treated as absent, the ignore line is appended
        lines = None
    if lines is None or SE_GITIGNORE_LINE not in [ln.strip() for ln in lines]:
        def add_line():
            with open(gi, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(("" if lines is None or not lines else "\n") + SE_GITIGNORE_LINE + "\n")
        retry_io(add_line)


def snapshot_baseline(project, session_id):
    """Governed projects only: callers check is_governed first, so a project without .se/state.json is never written to."""
    lines = git_status(project)
    ensure_tmp(project)
    write_text(baseline_path(project, session_id), json.dumps({"available": lines is not None, "lines": lines or []}))
    write_text(blocks_path(project, session_id), "0")


def cleanup_tmp(project, now=None):
    """Delete only files directly inside <project>/.se/tmp older than seven days."""
    now = now or time.time()
    removed = []
    base = tmp_dir(project)
    try:
        names = os.listdir(base)
    except OSError:
        return removed
    for name in names:
        path = os.path.join(base, name)
        try:
            if os.path.isfile(path) and now - os.path.getmtime(path) > TTL_SECONDS:
                os.remove(path)
                removed.append(name)
        except OSError:
            pass
    return removed


def handle_user_prompt_submit(data, project):
    """Returns (output dict or None, note)."""
    raw = data.get("prompt") or ""
    if raw.lstrip().startswith("<"):
        return None, "ignored: synthetic/system turn"
    prompt = raw.strip()
    exists, state = read_state(project)
    out = None
    note = "no /se command"

    if APPROVE_ATTEMPT_RE.match(prompt):
        m = APPROVE_RE.fullmatch(prompt)
        if not m:
            out = block("Not recorded. The approval must be exactly: /se approve G<0-5>, and for G0 add the lane: "
                        "/se approve G0 <fast|standard|controlled>.")
            note = "invalid approve form"
        else:
            gate, lane_arg = m.group(1), m.group(2)
            ok, reason = validate_approve(state if exists and state else None, gate, lane_arg)
            if exists and state is None:
                ok, reason = False, "state.json is unreadable. Archive it with /se archive after investigating."
            if not ok:
                out = block("Not recorded: " + reason)
                note = "approve rejected: " + reason
            else:
                try:
                    record_approval(project, state, gate, lane_arg, data, prompt)
                except StoreError as exc:
                    out = block(str(exc))
                    note = "approve %s not recorded: %s" % (gate, exc)
                else:
                    out = add_context("The user approved %s. %s" % (gate, context_line(state)))
                    note = "approved " + gate
    elif ARCHIVE_ATTEMPT_RE.match(prompt):
        if prompt != "/se archive":
            out = block("Not archived. The command is exactly: /se archive")
            note = "invalid archive form"
        elif not exists:
            out = block("There is no active run to archive.")
            note = "archive without run"
        else:
            try:
                run_id = archive_run(project, state, data, prompt)
            except StoreError as exc:
                out = block(str(exc))
                note = "archive not recorded: %s" % exc
            else:
                out = add_context("The user archived run %s. There is no active run now; wait for a new /se request." % run_id)
                note = "archived " + run_id
    elif prompt == "/se":
        note = "bare /se, no state change"
    elif prompt.startswith("/se ") or prompt.startswith("/se\n"):
        m = MAINTAIN_RE.fullmatch(prompt)
        if prompt in ("/se maintain",):
            out = block("Describe the change after the command: /se maintain <request>")
            note = "maintain without request"
        else:
            mode = "maintain" if m else "new"
            request = (m.group(1) if m else REQUEST_RE.fullmatch(prompt).group(1)).strip()
            if exists:
                out = add_context(
                    "A run is already active, so no new run was created. Do not start new work: ask the user whether "
                    "to resume it or archive it with /se archive. " + (context_line(state) if state else
                    "state.json is unreadable."))
                note = "run already active"
            else:
                try:
                    state = new_run(project, mode, request, data, prompt)
                except StoreError as exc:
                    out = block(str(exc))
                    note = "run not created: %s" % exc
                else:
                    out = add_context("The hook created run %s for the request %r. %s" % (state["run_id"], request,
                                                                                        context_line(state)))
                    note = "run created " + state["run_id"]

    if out is None and exists and state:
        out = add_context(context_line(state))
    # bookkeeping for Stop and temp-file hygiene (genuine prompts only)
    try:
        if is_governed(project):      # a project that is not governed is never written to
            snapshot_baseline(project, data.get("session_id"))
            cleanup_tmp(project)
    except (OSError, ValueError):
        pass
    return out, note


# --------------------------------------------------------------------------------------
# PreToolUse
# --------------------------------------------------------------------------------------
def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def allow_with_input(reason, new_input):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "permissionDecisionReason": reason, "updatedInput": new_input}}


def is_protected_rel(rel):
    low = rel.lower()
    return (low == ".se" or low.startswith(".se/") or low.startswith(".claude/hooks/") or low == ".claude/hooks"
            or low == ".claude/se-models.json" or re.match(r"^\.claude/settings[^/]*\.json$", low) is not None)


SHELL_PROTECTED_RES = (
    re.compile(r"(?<![\w.-])\.se(?![\w.-])"),
    re.compile(r"\.claude/hooks"),
    re.compile(r"\.claude/se-models\.json"),
    re.compile(r"\.claude/settings"),
)


def shell_mentions_protected(command):
    norm = (command or "").replace("\\", "/").lower()
    return any(rx.search(norm) for rx in SHELL_PROTECTED_RES)


def is_doc_path(rel):
    low = rel.lower()
    return low.startswith("docs/") or low in DOC_FILES


def edit_target(tool_input):
    return tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path") or ""


def load_models(project):
    """(config, error). Validates the router table schema."""
    path = os.path.join(project, ".claude", "se-models.json")
    try:
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except OSError:
        return None, ".claude/se-models.json is missing"
    except ValueError as exc:
        return None, ".claude/se-models.json is not valid JSON (%s)" % exc
    return validate_models(cfg)


def validate_models(cfg):
    if not isinstance(cfg, dict) or cfg.get("schema") != 1:
        return None, ".claude/se-models.json must be an object with schema 1"
    tiers = cfg.get("tiers")
    if not isinstance(tiers, dict) or not tiers or not all(isinstance(k, str) and isinstance(v, str) and v.strip()
                                                           for k, v in tiers.items()):
        return None, "se-models.json: 'tiers' must map tier names to non-empty model strings"
    roles = cfg.get("roles")
    if not isinstance(roles, dict) or not all(isinstance(v, str) and v in tiers for v in roles.values()):
        return None, "se-models.json: every entry of 'roles' must name a tier defined in 'tiers'"
    if cfg.get("default_tier") not in tiers:
        return None, "se-models.json: 'default_tier' must name a tier defined in 'tiers'"
    overrides = cfg.get("lane_overrides")
    if not isinstance(overrides, dict):
        return None, "se-models.json: 'lane_overrides' must be an object"
    for lane, table in overrides.items():
        if lane not in LANES or not isinstance(table, dict) or not all(
                t in tiers and isinstance(m, str) and m.strip() for t, m in table.items()):
            return None, "se-models.json: 'lane_overrides' must map fast|standard|controlled to {tier: model} with known tiers"
    return cfg, None


def expected_model(cfg, subagent_type, lane):
    tier = cfg["roles"].get(subagent_type, cfg["default_tier"])
    override = cfg["lane_overrides"].get(lane or "", {}) if lane else {}
    return override.get(tier) or cfg["tiers"][tier]


def agent_file_model(project, subagent_type):
    """(file_exists, model or None) from .claude/agents/<type>.md frontmatter."""
    if not subagent_type or re.search(r"[\\/]", subagent_type) or subagent_type.startswith("."):
        return False, None
    path = os.path.join(project, ".claude", "agents", subagent_type + ".md")
    if not os.path.isfile(path):
        return False, None
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    if not lines or lines[0].strip() != "---":
        return True, None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^model\s*:\s*(.*?)\s*(?:#.*)?$", line)
        if m:
            return True, m.group(1).strip().strip("\"'") or None
    return True, None


def norm_model(value):
    return (value or "").strip().lower()


def router_guard(data, project, state):
    tool_input = data.get("tool_input") or {}
    cfg, err = load_models(project)
    if err:
        return deny("Agent calls are blocked because the model router table is invalid: %s. Fix it, then retry." % err)
    sub = tool_input.get("subagent_type") or "general-purpose"
    expected = expected_model(cfg, sub, state.get("lane"))
    given = tool_input.get("model")
    if given:
        if norm_model(given) == norm_model(expected):
            return None
        new_input = dict(tool_input)
        new_input["model"] = expected
        return allow_with_input("router: model %r replaced by %r for subagent %r" % (given, expected, sub), new_input)
    exists, fm_model = agent_file_model(project, sub)
    if exists:
        if norm_model(fm_model) == norm_model(expected):
            return None
        return deny("Subagent %r must run on model %r (router table, lane %s) but .claude/agents/%s.md declares %r. "
                    "Set 'model: %s' in that file or call the Agent tool with model %r." % (
                        sub, expected, state.get("lane") or "not set", sub, fm_model, expected, expected))
    new_input = dict(tool_input)
    new_input["model"] = expected
    return allow_with_input("router: no model given for subagent %r; set to %r" % (sub, expected), new_input)


def handle_pre_tool_use(data, project):
    """Returns (output dict or None, note)."""
    tool = data.get("tool_name")
    tool_input = data.get("tool_input") or {}
    exists, state = read_state(project)

    if tool in EDIT_TOOLS:
        target = edit_target(tool_input)
        rel = rel_path(project, target)
        if rel is not None and is_protected_rel(rel):
            return deny("%s is protected: only the hook may change .se/, .claude/settings*.json, .claude/hooks/ and "
                        ".claude/se-models.json." % rel), "protected edit denied"
        if not exists:
            return None, "not governed"
        if rel is not None and is_doc_path(rel):
            return None, "doc edit allowed"
        if state is None:
            return deny("Code edits are blocked: .se/state.json is unreadable. The user must investigate."), "corrupt state"
        message = tamper_message(project, state)
        if message:
            return deny(message), "tamper"
        gate = missing_precode_gate(state)
        if gate is not None:
            lane = state.get("lane")
            why = ("no lane has been approved yet" if lane is None else
                   "gate %s of the %s lane has not been approved" % (gate, lane))
            return deny("Code edits are blocked: %s. Only docs/**, AGENTS.md, CLAUDE.md and CLAUDE.local.md may be edited now. "
                        "Ask the user to type: %s" % (why, approve_command(gate))), "gate %s missing" % gate
        return None, "code edit allowed"

    if tool in SHELL_TOOLS:
        if shell_mentions_protected(tool_input.get("command")):
            return deny("This command refers to a protected path (.se/, .claude/settings*.json, .claude/hooks/ or "
                        ".claude/se-models.json). Only the hook may change them."), "protected shell denied"
        return None, "shell not gated"

    if tool in AGENT_TOOLS and exists:
        if state is None:
            return deny("Agent calls are blocked: .se/state.json is unreadable. The user must investigate."), "corrupt state"
        out = router_guard(data, project, state)
        return out, ("router: pass" if out is None else out["hookSpecificOutput"]["permissionDecisionReason"][:90])
    return None, "no rule"


# --------------------------------------------------------------------------------------
# Stop
# --------------------------------------------------------------------------------------
def changed_paths(baseline_lines, current_lines):
    """Paths whose porcelain line differs between the two snapshots."""
    diff = set(baseline_lines) ^ set(current_lines)
    paths = []
    for line in diff:
        body = line[3:] if len(line) > 3 else line
        for part in body.split(" -> "):
            paths.append(part.strip().strip('"').replace("\\", "/"))
    return paths


def evidence_problems(message):
    """Rules ported from v1 check-stop-evidence (.ps1 lines 103-148, .sh lines 195-256) and
    lib/evidence-fields (.ps1 lines 15-36): one terminal status in declaration position, five evidence fields.
    Difference: v1 accepts a block with any ONE field present (evidence-fields.ps1:33-35, .sh:32-34); v2 requires all five."""
    lines = (message or "").splitlines()
    declared = []
    for line in lines:
        stripped_list = re.sub(r"^\s*([-+*]|\d+\.)\s+", "", line)
        if re.match(r"^\s*(\*\*)?Terminal\s+status\b", stripped_list, re.IGNORECASE):
            declared.append(line)
            continue
        bare = re.sub(r"^[`*_.:\s]+", "", stripped_list.strip())
        bare = re.sub(r"[`*_.:\s]+$", "", bare)
        if bare in STATUS_TOKENS:
            declared.append(line)
    count = len(re.findall(r"\b(%s)\b" % "|".join(STATUS_TOKENS), "\n".join(declared)))
    problems = []
    if count == 0:
        problems.append("no terminal status found in a formal declaration position (a 'Terminal status:' line, or a "
                        "line consisting solely of one of: %s)" % ", ".join(STATUS_TOKENS))
    elif count > 1:
        problems.append("%d terminal-status tokens found in declaration position, expected exactly 1" % count)
    missing, empty = [], []
    for field in EVIDENCE_FIELDS:
        rx = re.compile(r"^[\s>*-]*" + re.escape(field) + r":\s*(.*)$", re.IGNORECASE)
        hit = None
        for line in lines:
            m = rx.match(line)
            if m:
                hit = m
                break
        if hit is None:
            missing.append(field)
        elif not hit.group(1).strip():
            empty.append(field)
    if missing:
        problems.append("missing evidence field(s): %s" % ", ".join(missing))
    if empty:
        problems.append("evidence field(s) present but empty: %s" % ", ".join(empty))
    return problems


def handle_stop(data, project):
    """Returns (output dict or None, note)."""
    unreadable = None
    try:
        exists, state = read_state(project, raise_io=True)
    except FileNotFoundError:
        exists, state = False, None            # the state file went away between the check and the read: no run
    except OSError as exc:                     # includes DeadlineExceeded: state.json is locked, the lane cannot be known
        exists, state, unreadable = True, None, exc
    if unreadable is None and (not exists or state is None or state.get("lane") not in ("standard", "controlled")):
        return None, "stop: not active"
    sid = data.get("session_id")
    current = None if unreadable is not None else git_status(project)
    reason_active = None
    if unreadable is not None:
        # Same path as a missing baseline: the run may be governed, so the final message still needs its evidence block
        # (and the same block cap applies) instead of being allowed silently.
        reason_active = "state.json could not be read (%s)" % (getattr(unreadable, "strerror", None) or type(unreadable).__name__)
    elif current is None:
        reason_active = "git is unavailable"
    else:
        try:
            base = json.loads(read_text(baseline_path(project, sid)))
        except (OSError, ValueError):
            base = None
        if base is None or not base.get("available"):
            reason_active = "no usable git baseline for this session"
        else:
            paths = [p for p in changed_paths(base["lines"], current)
                     if not (p.lower().startswith("docs/") or p.startswith(".se/") or p == ".se")]
            if not paths:
                return None, "stop: no code change this turn"
            reason_active = "files outside docs/ changed this turn (%s)" % ", ".join(sorted(paths)[:5])
    problems = evidence_problems(data.get("last_assistant_message"))
    if not problems:
        return None, "stop: evidence present"
    ensure_tmp(project)              # governed run: the counter lives in .se/tmp
    try:
        count = int((read_text(blocks_path(project, sid)) or "0").strip() or 0)
    except (OSError, ValueError):
        count = 0
    if count >= MAX_STOP_BLOCKS:
        write_text(blocks_path(project, sid), "0")
        return ({"systemMessage": "se_hook: the final message still lacks the terminal status and evidence block after %d "
                                  "reminders; letting this turn end anyway. (%s)" % (MAX_STOP_BLOCKS, "; ".join(problems))},
                "stop: block cap reached, allowed with warning")
    write_text(blocks_path(project, sid), str(count + 1))
    reason = ("This turn needs a completion report (%s). Problems: %s. End your final message with exactly one line "
              "'Terminal status: <%s>' and these five lines, each with a value: %s." % (
                  reason_active, "; ".join(problems), "|".join(STATUS_TOKENS), "; ".join(f + ":" for f in EVIDENCE_FIELDS)))
    return block(reason), "stop: blocked (%d of %d)" % (count + 1, MAX_STOP_BLOCKS)


# --------------------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------------------
HANDLERS = {"user-prompt-submit": handle_user_prompt_submit, "pre-tool-use": handle_pre_tool_use, "stop": handle_stop}


def is_se_command(prompt):
    """True for a prompt that is the /se command: exactly "/se", or "/se" followed by whitespace (after leading whitespace).
    "/search foo" and "/session" are other commands."""
    text = prompt.lstrip()
    return text == "/se" or (text.startswith("/se") and text[3].isspace())


def run(event, data, project=None):
    project = project or project_dir(data)
    start_invocation()
    try:
        out, note = HANDLERS[event](data, project)
    except DeadlineExceeded as exc:
        # The files stayed locked for the whole invocation deadline. Each event answers visibly or fails closed.
        if event == "user-prompt-submit":
            out, note = block("Not processed: .se/ stayed locked past the %d s retry deadline (%s). Nothing was recorded. Close any "
                              "program that has the .se folder open (editor, antivirus scan, sync client) and type the command "
                              "again." % (INVOCATION_DEADLINE_S, exc.strerror)), "deadline exhausted (blocked)"
        elif event == "pre-tool-use" and os.path.exists(se_path(project, "state.json")):
            out, note = deny("se_hook could not read .se/ within the %d s retry deadline in a governed run (%s). Failing closed." % (
                INVOCATION_DEADLINE_S, exc.strerror)), "deadline exhausted (denied)"
        else:
            sys.stderr.write("se_hook %s error: %s\n" % (event, exc))
            out, note = None, "deadline exhausted (allowed)"
    except Exception as exc:  # noqa: BLE001 - a hook must never crash the session
        prompt = data.get("prompt") if isinstance(data.get("prompt"), str) else ""
        if event == "pre-tool-use" and os.path.exists(se_path(project, "state.json")):
            out, note = deny("se_hook internal error in a governed run (%s: %s). Failing closed." % (
                type(exc).__name__, exc)), "internal error"
        elif event == "user-prompt-submit" and is_se_command(prompt):
            # Backstop: a /se command is never silently dropped. Known causes are handled where they arise.
            sys.stderr.write("se_hook %s error: %s: %s\n" % (event, type(exc).__name__, exc))
            out, note = block("Not processed: se_hook hit an unexpected error (%s: %s) while handling this /se command. Nothing "
                              "is guaranteed to be recorded. Inspect .se/state.json and .se/approvals.log, then type the command "
                              "again." % (type(exc).__name__, exc)), "internal error (blocked /se command)"
        else:
            sys.stderr.write("se_hook %s error: %s: %s\n" % (event, type(exc).__name__, exc))
            out, note = None, "internal error (allowed)"
    log_path = os.environ.get("SE_HOOK_LOG")
    if log_path:
        try:
            tool_input = data.get("tool_input")
            summary = ({k: (v[:160] if isinstance(v, str) else v) for k, v in tool_input.items()}
                       if isinstance(tool_input, dict) else None)
            append_line(log_path, {"ts": now_iso(), "event": event, "tool": data.get("tool_name"),
                                   "prompt": data.get("prompt"), "input": summary, "note": note, "output": out}, retry=False)
        except OSError:
            pass
    return out


def main(argv=None, stdin=None):
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 1 or argv[0] not in HANDLERS:
        sys.stderr.write("usage: se_hook.py <user-prompt-submit|pre-tool-use|stop>\n")
        return 0
    raw = (stdin or sys.stdin).read()
    try:
        data = json.loads(raw)
    except ValueError:
        sys.stderr.write("se_hook: stdin is not JSON\n")
        # Malformed PreToolUse input in a governed project fails closed. Governance is read from CLAUDE_PROJECT_DIR (Claude
        # Code exports it to hook processes, hooks.md:480); when it is unset governance cannot be determined, so allow.
        project = os.environ.get("CLAUDE_PROJECT_DIR")
        if argv[0] == "pre-tool-use" and project and is_governed(project):
            sys.stdout.write(json.dumps(deny("se_hook could not parse the PreToolUse input in a governed run. Failing closed.")))
        return 0
    out = run(argv[0], data)
    if out is not None:
        sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
