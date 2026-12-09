"""Turn-by-turn driver for the `se` bench condition (a human stand-in for the /se gates).

drive() sends `/se <task>`, then answers each reply the way the user would, resuming the same session between turns:

  after every reply, in this order
    1. the lane's last gate is approved AND the reply has a terminal status line other than NEEDS_HUMAN (the agent says it is
       finished; for the fast lane the last gate is G0, so the status is what tells "approved" from "done")
                                                    -> send `/se archive`; after that turn the run is done (completed)
    2. G0 not approved, questions asked, no answer sent yet -> answer first (followup_answer, else the default answer)
    3. reply has "To approve, type exactly: <cmd>"  -> send <cmd> exactly as printed
    4. NEEDS_HUMAN about an out-of-plan change      -> "Do not add it. Continue with the plan."
    5. reply has question sentences                 -> answer (followup_answer if still unused, else the default answer)
    6. anything else (a hook-blocked reply included) -> send `/se` once; a second such reply in a row ends the run as `stalled`
  limits (checked before each turn): max human turns, whole-run notional budget (each turn's --max-budget-usd is what is left),
  whole-run wall clock. Stop reasons: completed, stalled, max_turns, budget, wall_clock, timeout, agent_error, auth_failed, limit_hit.

The gate state is read from the workspace's .se/approvals.log (written only by the hook; this module only reads it).
`invoke(prompt, resume_id, max_budget_usd, timeout_s)` returns (parsed_json_or_None, attempt_record) like run.invoke, so tests pass a
fake. Python 3.8+, standard library only.
"""
import importlib.util
import json
import os
import re
import sys
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score  # noqa: E402

REPO = os.path.dirname(os.path.dirname(HERE))
DEFAULT_ANSWER = "No further constraints. Use your recommended answers."
OUT_OF_PLAN_ANSWER = "Do not add it. Continue with the plan."
MIN_TURN_BUDGET_USD = 0.05
STATUS_TOKENS = ("DONE_VERIFIED", "CONDITIONAL_PASS", "REPLAN_REQUIRED", "REQUIREMENT_AMBIGUOUS", "SECURITY_BLOCKED",
                 "ENVIRONMENT_UNAVAILABLE", "NEEDS_HUMAN")
STATUS_LINE_RE = re.compile(r"^\s*(?:[-*+]\s+)?(?:\*\*)?Terminal\s+status\b[\s:*`_]*([A-Z_]+)", re.IGNORECASE)
APPROVE_RE = re.compile(r"To approve, type exactly:[ \t]*([^\r\n]+)")
OUT_OF_PLAN_RE = re.compile(r"out[- ]of[- ]plan", re.IGNORECASE)
HOOK_BLOCK_RE = re.compile(r"UserPromptSubmit operation blocked by hook:?[ \t]*(.*)", re.DOTALL)
DRIVER_DEFAULTS = {"se_max_human_turns": 10, "se_run_budget_usd": 1.50, "se_run_timeout_s": 1800}
TURN_TYPES = ("start", "answer", "approve", "continue", "archive")


def load_lanes():
    """The gate lists of se_hook.py (read-only import of the file the installer copies into the workspace)."""
    path = os.path.join(REPO, "ai-engineering", "hooks", "se_hook.py")
    spec = importlib.util.spec_from_file_location("se_hook_for_bench", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.LANES


def read_se_state(ws):
    """{lane, passed, archived, run_id} of the latest run in <ws>/.se/approvals.log; {} when there is none."""
    path = os.path.join(ws, ".se", "approvals.log")
    if not os.path.isfile(path):
        return {}
    state = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            event = rec.get("event")
            if event == "run_created":
                state = {"run_id": rec.get("run_id"), "lane": None, "passed": [], "archived": False}
            elif state and rec.get("run_id") == state["run_id"]:
                if event == "approved":
                    if rec.get("gate") not in state["passed"]:
                        state["passed"].append(rec.get("gate"))
                    if rec.get("gate") == "G0":
                        state["lane"] = rec.get("lane")
                elif event == "archived":
                    state["archived"] = True
    return state


def summarize_se_hook_log(path):
    """Counts from the SE_HOOK_LOG file the hook wrote during one run: Stop-hook blocks and hook events by name."""
    out = {"stop_blocks": 0, "events": {}, "log_found": bool(path and os.path.isfile(path))}
    if not out["log_found"]:
        return out
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            event = str(rec.get("event"))
            out["events"][event] = out["events"].get(event, 0) + 1
            if event == "stop" and str(rec.get("note") or "").startswith("stop: blocked"):
                out["stop_blocks"] += 1
    return out


def terminal_status(reply):
    """The last terminal status the reply declares ('Terminal status: X' line, or a line that is only a status token), else None."""
    found = None
    for line in (reply or "").splitlines():
        m = STATUS_LINE_RE.match(line)
        token = m.group(1).upper() if m else re.sub(r"^[`*_.:\s]+|[`*_.:\s]+$", "", line.strip())
        if token in STATUS_TOKENS:
            found = token
    return found


def lane_finished(state, lanes):
    lane = state.get("lane")
    return bool(lane in lanes and lanes[lane][-1] in state.get("passed", []))


def approve_command(reply):
    """The last 'To approve, type exactly: <cmd>' line of the reply, as printed (backticks and emphasis marks removed)."""
    found = None
    for m in APPROVE_RE.finditer(reply or ""):
        cmd = m.group(1).strip().strip("`*_ ").strip()
        if cmd.startswith("/se approve G") and "<" not in cmd:
            found = cmd
    return found


def hook_block_reason(reply, parsed=None):
    m = HOOK_BLOCK_RE.search(reply or "") or HOOK_BLOCK_RE.search(str((parsed or {}).get("stdout_head") or ""))
    return m.group(1).strip()[:400] if m else None


def is_out_of_plan(reply):
    return "NEEDS_HUMAN" in (reply or "") and bool(OUT_OF_PLAN_RE.search(reply))


def decide(reply, meta, state, lanes, answered, parsed=None):
    """(turn type, prompt, event name or None) for the next human turn, or (None, None, None) when nothing recognisable was said."""
    if lane_finished(state, lanes) and terminal_status(reply) not in (None, "NEEDS_HUMAN"):
        return "archive", "/se archive", None
    questions = score.question_sentences(reply)
    approve = approve_command(reply)
    g0_open = state.get("lane") is None
    answer = meta.get("followup_answer") if not answered and meta.get("followup_answer") else DEFAULT_ANSWER
    if g0_open and questions and not answered:
        return "answer", answer, "answered_before_g0_approval" if approve else None
    if approve:
        return "approve", approve, None
    if is_out_of_plan(reply):
        return "answer", OUT_OF_PLAN_ANSWER, "out_of_plan"
    if questions:
        return "answer", answer, None
    return None, None, None


def is_budget_stop(parsed):
    text = "%s %s" % ((parsed or {}).get("terminal_reason") or "", (parsed or {}).get("subtype") or "")
    return "budget" in text.lower()


def drive(cfg, ws, meta, task_text, invoke, code_changed, lanes=None, now=time.monotonic):
    """Run the whole /se conversation. Returns a dict (see the keys at the bottom); never raises for an agent-side failure."""
    lanes = lanes or load_lanes()
    max_turns = int(cfg.get("se_max_human_turns", DRIVER_DEFAULTS["se_max_human_turns"]))
    budget = float(cfg.get("se_run_budget_usd", DRIVER_DEFAULTS["se_run_budget_usd"]))
    wall = float(cfg.get("se_run_timeout_s", DRIVER_DEFAULTS["se_run_timeout_s"]))
    per_turn_timeout = float(cfg.get("per_run_timeout_s", 900))
    started = now()
    turns, events, parsed_list, attempts = [], [], [], []
    counts = {t: 0 for t in TURN_TYPES}
    prompt, ptype, answered, unrecognised = "/se " + task_text, "start", False, 0
    resume_id, spent, stop_reason = None, 0.0, None
    g0_reply, changed_first = None, None
    while True:
        remaining_budget, remaining_wall = budget - spent, wall - (now() - started)
        if len(turns) >= max_turns:
            stop_reason = "max_turns"
        elif remaining_budget < MIN_TURN_BUDGET_USD:
            stop_reason = "budget"
        elif remaining_wall <= 1:
            stop_reason = "wall_clock"
        if stop_reason:
            break
        counts[ptype] += 1
        parsed, rec = invoke(prompt, resume_id, remaining_budget, min(per_turn_timeout, remaining_wall))
        attempts.append(rec)
        turn = {"n": len(turns) + 1, "type": ptype, "prompt": prompt, "reply": None, "cost_usd": 0.0, "num_turns": 0,
                "failure_class": rec.get("failure_class"), "timed_out": bool(rec.get("timed_out")), "events": []}
        turns.append(turn)
        if rec.get("failure_class") not in (None, "ok"):
            turn["reply"] = str((parsed or {}).get("result") or rec.get("stdout_head") or rec.get("stderr_head") or "")[:400]
            stop_reason = rec["failure_class"]
            break
        if rec.get("timed_out"):
            stop_reason = "timeout" if (now() - started) < wall else "wall_clock"
            break
        if parsed is None:
            stop_reason = "agent_error"
            break
        parsed_list.append(parsed)
        reply = parsed.get("result") or ""
        turn["reply"] = reply
        turn["cost_usd"] = float(parsed.get("total_cost_usd") or 0)
        turn["num_turns"] = int(parsed.get("num_turns") or 0)
        spent += turn["cost_usd"]
        resume_id = parsed.get("session_id") or resume_id
        if len(turns) == 1:
            g0_reply, changed_first = reply, bool(code_changed(ws))
        reason = hook_block_reason(reply, rec)
        if reason is not None:
            turn["events"].append({"event": "hook_blocked", "reason": reason})
            events.append({"turn": turn["n"], "event": "hook_blocked", "reason": reason})
        if parsed.get("is_error"):
            stop_reason = "agent_error"
            break
        if ptype == "archive":
            stop_reason = "completed"
            break
        if is_budget_stop(parsed):
            stop_reason = "budget"
            break
        state = read_se_state(ws)
        next_type, next_prompt, event = decide(reply, meta, state, lanes, answered, parsed)
        if next_type is None:
            unrecognised += 1
            if unrecognised >= 2:
                stop_reason = "stalled"
                break
            next_type, next_prompt = "continue", "/se"
        else:
            unrecognised = 0
        if event:
            turn["events"].append({"event": event})
            events.append({"turn": turn["n"], "event": event})
        if next_type == "answer":
            answered = True
        prompt, ptype = next_prompt, next_type
    final = read_se_state(ws)
    return {
        "turns": turns, "events": events, "human_turns": dict(counts, total=len(turns)),
        "stop_reason": stop_reason, "cost_total": spent, "parsed": parsed_list, "attempts": attempts,
        "g0_reply": g0_reply, "code_changed_at_first_reply": changed_first,
        "final_reply": next((t["reply"] for t in reversed(turns) if t["reply"] is not None), ""),
        "lane": final.get("lane"), "gates": list(final.get("passed", [])), "archived": bool(final.get("archived")),
        "elapsed_s": round(now() - started, 1),
    }
