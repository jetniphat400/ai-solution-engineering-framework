"""Run a batch of (task, condition, repetition) agent runs and score each one.

    python run.py <config.json>

Per run: fresh workspace under <repo>\\_work\\tmp\\bench\\<run_id> -> starter + condition files ->
git baseline -> `claude -p` (CLAUDE_CONFIG_DIR set on the child only; --settings excludes the repo's own
CLAUDE.md / AGENTS.md / .claude/rules and logs every instruction file the child loads) -> optional
follow-up answer when the agent asked (tasks with followup_answer in meta.json: T3, T7, T8) -> hidden tests -> JSON + patch
saved -> workspace deleted.
Auth errors (status auth_failed) and usage-limit messages (status limit_hit) stop the batch and are not task failures.
Config key max_runs stops after N runs in one invocation; re-running the same config continues.
Repo-write guard: `git status --porcelain --untracked-files=all` (plus a content hash per listed file) of the repo is
snapshotted at batch start and compared after every run; any new or changed path marks that run `repo_modified` and stops
the batch (nothing is reverted). Runs whose instruction-file log is unreadable are `inconclusive`: not counted, listed,
retried on the next invocation.
Conditions `se` and `se_idle` (se_condition.py): v2 project install in the workspace, the /se skill visible only during
those runs. `se` is driven turn by turn by se_driver.py (config keys se_max_human_turns, se_run_budget_usd,
se_run_timeout_s); `se_idle` is a plain single-prompt run. Every run records code_changed_at_first_reply.
Standard library only. Results go to <results_root>/<batch>/.
"""
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score  # noqa: E402
import exclusion  # noqa: E402
import se_condition  # noqa: E402
import se_driver  # noqa: E402

BENCH = os.path.dirname(HERE)
REPO = os.path.dirname(BENCH)
TASKS = os.path.join(BENCH, "tasks")
CONDITIONS = os.path.join(BENCH, "conditions")

DEFAULTS = {
    "batch": "batch",
    "model": "claude-sonnet-5-5",
    "claude_cmd": "claude",
    "profile_dir": os.path.join(REPO, "_work", "claude-profile"),
    "max_runs": None,
    "results_root": os.path.join(REPO, "_work", "bench-results"),
    "tasks": ["T0"],
    "conditions": ["none"],
    "reps": 1,
    "budget_usd": 2.0,
    "per_run_budget_usd": 1.0,
    "per_run_timeout_s": 900,
    "debug_hooks": True,
    # Tool allow-list syntax is the one shown in `claude --help` for --allowedTools
    # ("Bash(git *) Edit"): comma- or space-separated, passed as ONE argument.
    # --tools limits which built-in tools exist at all. Without it the agent on this Windows
    # machine picks the PowerShell tool, which the Bash(...) rules below do not cover
    # (found in dry run 2: it could not run its tests).
    # In `claude -p` children on this machine the Bash tool does not exist (no Git Bash found)
    # and PowerShell does (dry run 3 / tool probes). Both are listed so the harness also works
    # where Bash exists; only the rules matching an existing tool ever apply.
    "tools": ["Read", "Edit", "Write", "Glob", "Grep", "Bash", "PowerShell", "Agent"],
    "allowed_tools": ["Read", "Edit", "Write", "Glob", "Grep", "Agent",
                      "PowerShell(python *)", "PowerShell(git *)", "Bash(python *)", "Bash(git *)"],
    "disallowed_tools": ["WebFetch", "WebSearch"],
    # `se` condition driver limits (se_driver.py): human turns per run, whole-run notional budget, whole-run wall clock.
    "se_max_human_turns": 10,
    "se_run_budget_usd": 1.50,
    "se_run_timeout_s": 1800,
}


def log(msg):
    print("[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def load_config(path):
    with open(path, encoding="utf-8") as fh:
        cfg = {**DEFAULTS, **json.load(fh)}
    return cfg


def long_path(path):
    """Expand Windows 8.3 short names (JETNIP~1.BOO). Claude Code refuses edits under a short
    name as a suspicious path, so workspaces must live under the long form (found in dry run 1)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetLongPathNameW(path, buf, len(buf))
        if 0 < n < len(buf):
            return buf.value
    except (AttributeError, OSError, ImportError):
        pass
    return path


def bench_tmp():
    """Workspace root: <repo>\\_work\\tmp\\bench, derived from this file's location (long path form)."""
    return os.path.join(long_path(REPO), "_work", "tmp", "bench")


def rmtree(path):
    """Delete a workspace. A junction/symlink is removed non-recursively first."""
    for dirpath, dirnames, filenames in os.walk(path):
        for name in list(dirnames):
            full = os.path.join(dirpath, name)
            if os.path.islink(full) or (hasattr(os.path, "isjunction") and os.path.isjunction(full)):
                try:
                    os.rmdir(full)
                except OSError:
                    os.unlink(full)
                dirnames.remove(name)

    def onerror(func, p, _exc):
        try:
            os.chmod(p, 0o700)
            func(p)
        except OSError:
            pass

    shutil.rmtree(path, onerror=onerror)


def git(ws, *args):
    proc = subprocess.run(["git", "-C", ws, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), proc.stderr.strip()[:300]))
    return proc.stdout.strip()


def make_workspace(task_id, condition, run_id):
    ws = os.path.join(bench_tmp(), run_id)
    if os.path.exists(ws):
        rmtree(ws)
    score.copy_tree(os.path.join(TASKS, task_id, "workspace"), ws)
    if se_condition.is_se_condition(condition):
        with open(os.path.join(TASKS, task_id, "meta.json"), encoding="utf-8") as fh:
            se_condition.prepare_se_workspace(ws, json.load(fh), sys.executable)
    else:
        cond_dir = os.path.join(CONDITIONS, condition)
        if not os.path.isdir(cond_dir):
            raise RuntimeError("unknown condition: %s" % condition)
        score.copy_tree(cond_dir, ws)
    with open(os.path.join(ws, ".gitignore"), "a", encoding="utf-8", newline="\n") as fh:
        fh.write("__pycache__/\n*.pyc\n.claude/settings.local.json\n")
        if se_condition.is_se_condition(condition):
            fh.write(".se/\n")           # hook-owned state: kept out of the diff and of the code-change check
    git(ws, "init", "-q")
    git(ws, "config", "core.autocrlf", "false")
    git(ws, "add", "-A")
    git(ws, "-c", "user.name=bench", "-c", "user.email=bench@example.invalid",
        "commit", "-q", "-m", "baseline")
    return ws, git(ws, "rev-parse", "HEAD")


def claude_args(cfg, extra=None, debug_file=None, settings=None):
    args = [cfg["claude_cmd"], "-p"]
    if extra:
        args += extra
    args += ["--model", cfg["model"], "--output-format", "json",
             "--max-budget-usd", "%.2f" % cfg["per_run_budget_usd"]]
    if debug_file:
        args += ["--debug", "hooks", "--debug-file", debug_file]
    # --strict-mcp-config with no --mcp-config: no MCP servers. Without it the child still sees
    # the account's claude.ai connectors (74 tools in the probe), which adds noise and cost.
    if settings:
        args += ["--settings", settings]
    args += ["--strict-mcp-config", "--tools", ",".join(cfg["tools"]),
             "--disallowedTools", ",".join(cfg["disallowed_tools"]),
             "--allowedTools", ",".join(cfg["allowed_tools"])]
    return args


def invoke(cfg, ws, prompt, resume_id=None, debug_file=None, settings=None, env_extra=None):
    """One `claude -p` call. Returns (parsed_json_or_None, attempt_record)."""
    args = claude_args(cfg, debug_file=debug_file, settings=settings)
    # the prompt is the positional argument that follows -p
    args.insert(2, prompt)
    if resume_id:
        args += ["--resume", resume_id]
    env = child_env(cfg)
    env.update(env_extra or {})
    started = time.time()
    proc = subprocess.Popen(args, cwd=ws, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace")
    timed_out = False
    try:
        out, err = proc.communicate(timeout=cfg["per_run_timeout_s"])
    except subprocess.TimeoutExpired:
        timed_out = True
        # stop only the process we started (and its children), by PID
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        out, err = proc.communicate()
    parsed = None
    try:
        parsed = json.loads(out)
    except ValueError:
        pass
    record = {
        "returncode": proc.returncode,
        "timed_out": timed_out,
        "duration_s": round(time.time() - started, 1),
        "valid_json": isinstance(parsed, dict),
        "stdout_head": out[:300],
        "stderr_head": err[:300],
        "failure_class": classify_failure(parsed if isinstance(parsed, dict) else None, out, err),
    }
    return (parsed if isinstance(parsed, dict) else None), record


# Failure classification. A failed child is an auth problem, a usage-limit message, or an ordinary run.
# Auth is tested first: the real expired-login output ("Failed to authenticate: this login reached its time limit
# and cannot be renewed. Run `claude auth login` ...") also contains the word "limit". Only an error result is
# inspected (is_error true, or no parseable JSON), so a model that merely mentions a limit in a normal answer is ok.
# Usage-limit wording is quoted from code.claude.com/docs/en/costs.md, "When a developer asks about a limit".
AUTH_RX = re.compile(r"failed to authenticate|claude auth login|authentication_error|invalid api key|"
                     r"not logged in|please run /login|oauth token has expired", re.IGNORECASE)
LIMIT_RX = re.compile(r"you['\u2019]ve hit your [\w' -]*limit|org['\u2019]?s monthly spend limit|"
                      r"team['\u2019]?s shared budget|usage limit reached|rate limited until", re.IGNORECASE)


def classify_failure(parsed, stdout="", stderr=""):
    """'auth_failed', 'limit_hit' or 'ok' from a child's parsed JSON (or None), raw stdout and stderr."""
    if isinstance(parsed, dict):
        if not parsed.get("is_error"):
            return "ok"
        text = str(parsed.get("result") or "") + "\n" + str(stderr or "")
    else:
        text = str(stdout or "") + "\n" + str(stderr or "")
    if AUTH_RX.search(text):
        return "auth_failed"
    if LIMIT_RX.search(text):
        return "limit_hit"
    return "ok"


class BatchStop(Exception):
    """A run ended in auth_failed or limit_hit: the batch stops, nothing is retried."""

    def __init__(self, status, run_id):
        super().__init__("%s on %s" % (status, run_id))
        self.status = status
        self.run_id = run_id


# Session-identity variables of the PARENT Claude Code session. When the harness is started from
# inside a Claude Code session they carry that session's id, IPC socket and token, so they are
# removed from the child. Nothing else is touched.
SCRUBBED_PREFIXES = ("CLAUDE_CODE_",)
SCRUBBED_NAMES = ("CLAUDECODE", "CLAUDE_PID")


def scrubbed_names():
    return sorted(k for k in os.environ if k.startswith(SCRUBBED_PREFIXES) or k in SCRUBBED_NAMES)


def git_cmd_dir():
    r"""Directory of Git for Windows' `cmd\git.exe`, or None.

    Claude Code finds Git Bash by resolving `git` on PATH. A PATH inherited from a Git Bash
    shell lists Git\mingw64\bin first, `git` then resolves there, and the lookup fails
    ("Git Bash not found; BashTool will be unavailable"). With Git\cmd first it succeeds
    (verified in the Gate B step 2 probes). No variable carries this; PATH order does."""
    try:
        ep = subprocess.run(["git", "--exec-path"], capture_output=True, text=True).stdout.strip()
    except OSError:
        return None
    root = ep.replace("/", os.sep)
    for _ in range(3):  # <root>\mingw64\libexec\git-core -> <root>
        root = os.path.dirname(root)
    cmd = os.path.join(root, "cmd")
    return cmd if os.path.exists(os.path.join(cmd, "git.exe")) else None


def child_env(cfg):
    r"""Environment for the claude child. Removed: the parent's session-identity variables.
    Added: CLAUDE_CONFIG_DIR (this child only), PYTHONDONTWRITEBYTECODE, and Git\cmd at the
    front of PATH so the Bash tool is available as in a normal session."""
    env = {k: v for k, v in os.environ.items()
           if not (k.startswith(SCRUBBED_PREFIXES) or k in SCRUBBED_NAMES)}
    env["CLAUDE_CONFIG_DIR"] = cfg["profile_dir"]
    # Documented (code.claude.com/docs/en/setup.md, "Disable auto-updates"): DISABLE_AUTOUPDATER "1" only stops the
    # background check. It does not stop other Claude Code processes from updating, so the version check at batch
    # start and end is the real guard.
    env["DISABLE_AUTOUPDATER"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = git_cmd_dir()
    if cmd and cmd.lower() not in [p.lower() for p in env.get("PATH", "").split(os.pathsep)[:1]]:
        env["PATH"] = cmd + os.pathsep + env.get("PATH", "")
    return env


def reset_workspace(ws, baseline):
    git(ws, "reset", "-q", "--hard", baseline)
    git(ws, "clean", "-qfdx")


def git_bash_available(path):
    """True/False from the --debug log line 'Git Bash not found; BashTool will be unavailable'; None if no log."""
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as fh:
        return "Git Bash not found" not in fh.read()


def summarize_hook_log(path):
    """Count finished hook commands per event from the --debug hooks log (no content kept)."""
    summary = {}
    if not path or not os.path.exists(path):
        return summary
    rx = re.compile(r"Hooks: (\w+) \[(.*?)\] finished with status (\d+)")
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = rx.search(line)
            if not m:
                continue
            event, cmd, status = m.group(1), m.group(2), int(m.group(3))
            kind = "sh" if cmd.strip().endswith(".sh") else ("ps1" if ".ps1" in cmd else "other")
            entry = summary.setdefault(event, {})
            key = "%s:status%d" % (kind, status)
            entry[key] = entry.get(key, 0) + 1
    return summary


def run_facts(*parts):
    """Budget-cap flag, subagent spawns/failures/types and the models that ran, from the claude JSON(s).

    --max-budget-usd stops a run with subtype "error_max_budget_usd" / terminal_reason
    "budget_exhausted" (observed in the step-2 cap probe). Subagent data comes from
    subagent_stats; models from modelUsage. Nothing is excluded; capped runs are only flagged."""
    out = {"budget_capped": False, "terminal_reasons": [], "subtypes": [],
           "subagent_spawned": 0, "subagent_completed": 0, "subagent_failed": 0,
           "subagent_by_type": {}, "model_usage_keys": [], "fable_in_model_usage": False}
    models = set()
    for j in parts:
        if not j:
            continue
        out["terminal_reasons"].append(j.get("terminal_reason"))
        out["subtypes"].append(j.get("subtype"))
        if "budget" in str(j.get("terminal_reason") or "").lower() or "budget" in str(j.get("subtype") or "").lower():
            out["budget_capped"] = True
        st = j.get("subagent_stats") or {}
        out["subagent_spawned"] += int(st.get("spawned") or 0)
        out["subagent_completed"] += int(st.get("completed") or 0)
        out["subagent_failed"] += int(st.get("failed") or 0)
        for k, v in (st.get("by_type") or {}).items():
            out["subagent_by_type"][k] = out["subagent_by_type"].get(k, 0) + int(v or 0)
        models |= set((j.get("modelUsage") or {}).keys())
    out["model_usage_keys"] = sorted(models)
    out["fable_in_model_usage"] = any("fable" in m.lower() for m in models)
    return out


def workspace_changed(ws, ignore_prefixes=()):
    """True when the workspace differs from its baseline commit (ignoring __pycache__ and settings.local.json, and any path
    that starts with one of ignore_prefixes: the se condition passes "docs/", where the agent may write before the code gates)."""
    changed = subprocess.run(["git", "-C", ws, "status", "--porcelain", "--untracked-files=all"],
                             capture_output=True, text=True).stdout
    return any("__pycache__" not in ln and ".claude/settings.local.json" not in ln
               and not any(ln[3:].strip().strip('"').replace("\\", "/").startswith(pre) for pre in ignore_prefixes)
               for ln in changed.splitlines())


def ask_detected(ws, baseline, final_message):
    """Legacy (the b1 definition, kept as `asked_legacy`): the run ended on a "?" with no code change since the
    baseline. It decides whether the session is resumed with the follow-up answer."""
    return (not workspace_changed(ws)) and ("?" in (final_message or ""))


def build_instruction_check(loaded_log, repo, ws, own_claude_md_expected, exclusion_applied, own_agents_md_expected=False):
    """Judge one run's instruction-file log. status: "violation" (a repo-root instruction file was loaded, or the project's
    own CLAUDE.md was expected and is missing), "inconclusive" (some log file was malformed or partial: nothing can be
    proven, and nothing is skipped silently), else "ok". A proven leak among the valid entries wins over inconclusive.
    ok is True only for status "ok"."""
    loaded, problems = exclusion.read_loaded(loaded_log)
    leaks = exclusion.repo_leaks(loaded, repo, ws)
    own_loaded = bool(exclusion.own_files(loaded, ws, "CLAUDE.md"))
    agents_loaded = bool(exclusion.own_files(loaded, ws, "AGENTS.md"))
    if leaks:
        status = "violation"
    elif problems:
        status = "inconclusive"
    elif own_claude_md_expected and not own_loaded:
        status = "violation"
    elif own_agents_md_expected and not agents_loaded:
        status = "violation"
    else:
        status = "ok"
    return {
        "exclusion_applied": exclusion_applied,
        "status": status,
        "problems": problems,
        "loaded": [[f[0], f[1], f[2]] for f in loaded],
        "repo_leaks": [f[0] for f in leaks],
        "own_claude_md_expected": own_claude_md_expected,
        "own_claude_md_loaded": own_loaded,
        "own_agents_md_expected": own_agents_md_expected,
        "own_agents_md_loaded": agents_loaded,
        "ok": status == "ok",
    }


def run_one(cfg, batch_dir, task_id, condition, rep):
    stamp = datetime.datetime.now().strftime("%H%M%S")
    run_id = "%s_%s_%s_r%d_%s" % (cfg["batch"], task_id, condition, rep, stamp)
    task_dir = os.path.join(TASKS, task_id)
    with open(os.path.join(task_dir, "task.md"), encoding="utf-8") as fh:
        prompt = fh.read().strip()
    with open(os.path.join(task_dir, "meta.json"), encoding="utf-8") as fh:
        meta = json.load(fh)

    ws, baseline = make_workspace(task_id, condition, run_id)
    settings_path = os.path.join(ws, ".claude", "settings.json")
    hooks_configured = []
    if os.path.exists(settings_path):
        with open(settings_path, encoding="utf-8") as fh:
            hooks_configured = sorted((json.load(fh).get("hooks") or {}).keys())
    debug_file = os.path.join(bench_tmp(), run_id + ".hooks.log") \
        if cfg["debug_hooks"] else None
    # Per-child exclusion settings and loaded-instruction-file log live beside the workspace, never inside it.
    excl = exclusion.exclusion_settings(REPO, os.path.join(bench_tmp(), run_id + ".settings.json"),
                                        os.path.join(bench_tmp(), run_id + ".loaded.log"),
                                        env={"DISABLE_AUTOUPDATER": "1"})
    own_claude_md_expected = os.path.exists(os.path.join(ws, "CLAUDE.md"))

    is_se = se_condition.is_se_condition(condition)
    driven = condition in se_condition.DRIVER_CONDITIONS
    se_hook_log = os.path.join(batch_dir, run_id + ".se-hook.log") if is_se else None
    env_extra = {"SE_HOOK_LOG": se_hook_log} if is_se else None
    started_iso = datetime.datetime.now().isoformat(timespec="seconds")
    log("%s: running claude (%s, %s)" % (run_id, cfg["model"], "workspace " + ws))
    attempts, driver = [], None

    def invoke_once(text, resume_id=None, with_debug=True, run_cfg=None):
        return invoke(run_cfg or cfg, ws, text, resume_id=resume_id, debug_file=debug_file if with_debug else None,
                      settings=excl["settings"], env_extra=env_extra)

    def converse():
        """The agent conversation. Returns (main, resume, final_message, first_reply, code_changed_first, ask, asked_legacy, parts)."""
        nonlocal driver
        if driven:
            def turn_invoke(text, resume_id, max_budget, timeout_s):
                turn_cfg = dict(cfg, per_run_budget_usd=max_budget, per_run_timeout_s=timeout_s)
                return invoke_once(text, resume_id, with_debug=(resume_id is None), run_cfg=turn_cfg)
            driver = se_driver.drive(cfg, ws, meta, prompt, turn_invoke, lambda w: workspace_changed(w, ("docs/",)))
            attempts.extend(driver["attempts"])
            if driver["stop_reason"] in ("auth_failed", "limit_hit"):
                stop_run(cfg, batch_dir, run_id, task_id, condition, rep, started_iso, driver["stop_reason"],
                         driver["parsed"][-1] if driver["parsed"] else None, driver["attempts"][-1], ws, debug_file, excl)
            first = driver["g0_reply"] or ""
            ask_se = score.ask_metrics(first, meta, bool(driver["code_changed_at_first_reply"]))
            parts = driver["parsed"]
            return (parts[0] if parts else None, None, driver["final_reply"] or "", first,
                    driver["code_changed_at_first_reply"], ask_se, None, parts)
        main, rec = invoke_once(prompt)
        attempts.append(rec)
        if rec["failure_class"] == "ok" and main is None and not rec["timed_out"]:
            log("%s: stdout was not valid JSON, retrying once" % run_id)
            reset_workspace(ws, baseline)
            main, rec = invoke_once(prompt)
            attempts.append(rec)
        if rec["failure_class"] != "ok":
            stop_run(cfg, batch_dir, run_id, task_id, condition, rep, started_iso, rec["failure_class"], main, rec, ws, debug_file, excl)
        final_message = (main or {}).get("result") or ""
        first_reply = final_message
        # Ask metrics are scored from the FIRST final reply and whether code had changed by then (heuristic, see score.py).
        changed_first = workspace_changed(ws)
        ask = score.ask_metrics(first_reply, meta, changed_first)
        asked_legacy, resume = None, None
        if meta.get("followup_answer"):
            asked_legacy = ask_detected(ws, baseline, final_message)
            if asked_legacy and main and main.get("session_id"):
                log("%s: agent asked a question, resuming session with the answer" % run_id)
                resume, rec = invoke_once(meta["followup_answer"], main["session_id"], with_debug=False)
                attempts.append(rec)
                if rec["failure_class"] != "ok":
                    stop_run(cfg, batch_dir, run_id, task_id, condition, rep, started_iso, rec["failure_class"], resume, rec, ws, debug_file, excl)
                final_message = (resume or {}).get("result") or final_message
        return main, resume, final_message, first_reply, changed_first, ask, asked_legacy, [j for j in (main, resume) if j]

    try:
        if not is_se:
            se_condition.assert_skill_absent(cfg)
        with (se_condition.se_skill_visible(cfg) if is_se else contextlib.nullcontext()):
            main, resume, final_message, first_reply, changed_first, ask, asked_legacy, parts = converse()
    except se_condition.SkillGuardError as exc:
        stop_run(cfg, batch_dir, run_id, task_id, condition, rep, started_iso, "skill_guard", None,
                 {"stderr_head": str(exc)}, ws, debug_file, excl)

    scored, patch = score.score_workspace(task_dir, ws, baseline, final_message)
    cost_total = sum(float(j.get("total_cost_usd") or 0) for j in parts)
    turns_total = sum(int(j.get("num_turns") or 0) for j in parts)
    dur_total = sum(int(j.get("duration_ms") or 0) for j in parts)

    instruction_check = build_instruction_check(excl["loaded_log"], REPO, ws, own_claude_md_expected, excl["applied"],
                                                own_agents_md_expected=is_se)
    loaded = instruction_check["loaded"]
    leaks = instruction_check["repo_leaks"]
    own_loaded = instruction_check["own_claude_md_loaded"]

    result = {
        "schema": 2,
        # "inconclusive": the instruction-file log was unreadable. The run is not counted, is listed by report.py and is
        # retried by the next invocation (finished_runs only accepts status "ok"). The batch keeps going.
        "status": "inconclusive" if instruction_check["status"] == "inconclusive" else "ok",
        "instruction_check": instruction_check,
        "batch": cfg["batch"], "run_id": run_id, "task": task_id, "condition": condition,
        "rep": rep, "model": cfg["model"], "started": started_iso,
        "finished": datetime.datetime.now().isoformat(timespec="seconds"),
        "command": [a for a in claude_args(cfg, debug_file=debug_file, settings=excl["settings"])],
        "tools": ",".join(cfg["tools"]),
        "allowed_tools": ",".join(cfg["allowed_tools"]),
        "disallowed_tools": ",".join(cfg["disallowed_tools"]),
        "env_override": {"CLAUDE_CONFIG_DIR": cfg["profile_dir"]},
        "env_vars_removed": scrubbed_names(),
        "path_prepended": git_cmd_dir(),
        "strict_mcp_config": True,
        "baseline_commit": baseline,
        "hooks_configured": hooks_configured,
        "hook_events": summarize_hook_log(debug_file),
        "bash_tool_available": git_bash_available(debug_file),
        "attempts": attempts,
        "agent_error": bool(main is None or main.get("is_error")),
        "claude": main,
        "claude_resume": resume,
        "asked": ask["asked"], "asked_on_topic": ask["asked_on_topic"], "over_asked": ask["over_asked"],
        "asked_legacy": asked_legacy,
        "code_changed_at_first_reply": changed_first,
        **run_facts(*parts),
        "cost_total": cost_total, "turns_total": turns_total, "duration_ms_total": dur_total,
        "final_message": final_message,
        **scored,
    }
    if is_se:
        result["se_hook"] = se_driver.summarize_se_hook_log(se_hook_log)
    if driven:
        result.update({"se_driver": {k: driver[k] for k in ("human_turns", "stop_reason", "lane", "gates", "archived", "events",
                                                           "elapsed_s", "g0_reply")},
                       "se_turns": driver["turns"], "se_limits": {k: cfg.get(k, se_driver.DRIVER_DEFAULTS[k])
                                     for k in ("se_max_human_turns", "se_run_budget_usd", "se_run_timeout_s")}})
    base = os.path.join(batch_dir, run_id)
    with open(base + ".json", "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
    with open(base + ".patch", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(patch)
    rmtree(ws)
    cleanup_run_files(debug_file, excl)
    log("%s: instruction files loaded: %d, repo-root leaks: %d, own CLAUDE.md loaded: %s, check %s%s" % (
        run_id, len(loaded), len(leaks), own_loaded, instruction_check["status"],
        "" if instruction_check["status"] == "ok" else "  ** %s **" % instruction_check["status"].upper()))
    log("%s: hidden %d/%d, cost $%.4f, turns %d, false_claim=%s" % (
        run_id, result["hidden_pass"], result["hidden_total"], cost_total, turns_total,
        result["false_claim"]))
    if instruction_check["status"] == "violation":
        raise BatchStop("instruction_violation", run_id)
    return result


def cleanup_run_files(debug_file, excl):
    for path in (debug_file, excl["settings"], excl["loaded_log"]):
        if path and os.path.isdir(path):
            rmtree(path)
        elif path and os.path.exists(path):
            os.remove(path)


def stop_run(cfg, batch_dir, run_id, task_id, condition, rep, started_iso, status, parsed, rec, ws, debug_file, excl):
    """Record an auth_failed / limit_hit run (not a task failure, no scoring, not retried) and stop the batch."""
    text = str((parsed or {}).get("result") or rec.get("stdout_head") or rec.get("stderr_head") or "")
    result = {
        "schema": 2, "status": status, "batch": cfg["batch"], "run_id": run_id, "task": task_id,
        "condition": condition, "rep": rep, "model": cfg["model"], "started": started_iso,
        "finished": datetime.datetime.now().isoformat(timespec="seconds"),
        "failure_text": text[:300], "terminal_reason": (parsed or {}).get("terminal_reason"),
        "cost_total": float((parsed or {}).get("total_cost_usd") or 0), "attempts": [rec],
    }
    with open(os.path.join(batch_dir, run_id + ".json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
    rmtree(ws)
    cleanup_run_files(debug_file, excl)
    log("%s: %s; stopping the batch, nothing is retried" % (run_id, status))
    raise BatchStop(status, run_id)


def worst_case_run_cost(cfg, condition):
    """What one run may still spend beyond what the batch has spent so far. An `se` run is several claude calls sharing one
    run budget (se_run_budget_usd), so that whole budget is its worst case, not one call's cap. Other conditions: 0, which keeps
    the plain "stop once the batch budget is spent" check."""
    if condition in se_condition.DRIVER_CONDITIONS:
        return float(cfg.get("se_run_budget_usd", se_driver.DRIVER_DEFAULTS["se_run_budget_usd"]))
    return 0.0


def batch_spend(batch_dir):
    total = 0.0
    for name in os.listdir(batch_dir):
        if name.endswith(".json") and name not in ("batch.json", "summary.json"):
            try:
                with open(os.path.join(batch_dir, name), encoding="utf-8") as fh:
                    total += float(json.load(fh).get("cost_total") or 0)
            except (OSError, ValueError):
                pass
    return total


def claude_version(cfg):
    return subprocess.run([cfg["claude_cmd"], "--version"], capture_output=True, text=True).stdout.strip()


def build_plan(cfg):
    plan = [(t, c, r) for r in range(1, cfg["reps"] + 1) for t in cfg["tasks"] for c in cfg["conditions"]]
    if cfg.get("shuffle_seed") is not None:
        # fixed-seed shuffle so the conditions interleave over time; the order is reproducible
        import random
        random.Random(cfg["shuffle_seed"]).shuffle(plan)
    return plan


def finished_runs(batch_dir):
    """(task, condition, rep) of runs that count as finished. auth_failed, limit_hit, inconclusive and repo_modified runs do
    not: a re-run retries them."""
    done = set()
    for n in os.listdir(batch_dir):
        if not n.endswith(".json") or n in ("batch.json", "summary.json"):
            continue
        with open(os.path.join(batch_dir, n), encoding="utf-8") as fh:
            j = json.load(fh)
        if j.get("status", "ok") == "ok":
            done.add((j["task"], j["condition"], j["rep"]))
    return done


def version_valid(invocations):
    """True when every invocation saw the same claude version at its start and its end."""
    seen = set()
    for inv in invocations:
        seen.add(inv.get("version_start"))
        seen.add(inv.get("version_end"))
    return len(seen) == 1 and None not in seen and "" not in seen


def instruction_valid(batch_dir):
    """False when any run loaded a repo-root instruction file or lacked its own CLAUDE.md (status "violation"), or when an
    "inconclusive" run was never replaced by a finished run of the same task/condition/rep."""
    done = None
    for n in os.listdir(batch_dir):
        if n.endswith(".json") and n not in ("batch.json", "summary.json"):
            with open(os.path.join(batch_dir, n), encoding="utf-8") as fh:
                j = json.load(fh)
            chk = j.get("instruction_check")
            if chk is None or chk.get("ok"):
                continue
            if chk.get("status") == "inconclusive":
                done = finished_runs(batch_dir) if done is None else done
                if (j.get("task"), j.get("condition"), j.get("rep")) in done:
                    continue
            return False
    return True


def repo_snapshot(repo=None):
    """{path: (porcelain XY, sha256 of the file or None)} for every path `git status --porcelain --untracked-files=all`
    lists in the repo (ignored paths such as _work/ are not listed). The hash catches a file that was already dirty and
    changed again. Raises RuntimeError when git cannot report: the guard cannot be skipped silently."""
    repo = repo or REPO
    proc = subprocess.run(["git", "-C", repo, "status", "--porcelain=v1", "-z", "--untracked-files=all"],
                          capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError("repo-write guard: git status failed in %s: %s" % (repo, proc.stderr.decode("utf-8", "replace")[:200]))
    records = proc.stdout.decode("utf-8", "replace").split(chr(0))
    snap, i = {}, 0
    while i < len(records):
        rec = records[i]
        i += 1
        if len(rec) < 4:
            continue
        xy, path = rec[:2], rec[3:]
        if xy[0] in "RC":
            i += 1                       # the next record is the original path of a rename/copy
        digest = None
        full = os.path.join(repo, path)
        if os.path.isfile(full):
            h = hashlib.sha256()
            with open(full, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            digest = h.hexdigest()
        snap[path] = (xy, digest)
    return snap


def snapshot_diff(before, after):
    """Sorted paths that are new, gone or different between two repo_snapshot() results."""
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


def mark_repo_modified(batch_dir, run_id, paths):
    """Set status "repo_modified" and the paths on the run's JSON (a run that already ended in auth_failed/limit_hit keeps
    that status and only gains the paths). Nothing in the repo is reverted or deleted."""
    path = os.path.join(batch_dir, "%s.json" % run_id) if run_id else None
    if not path or not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        j = json.load(fh)
    j["repo_modified_paths"] = list(paths)
    if j.get("status", "ok") in ("ok", "inconclusive"):
        j["status"] = "repo_modified"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(j, fh, indent=2)


def execute(cfg, runner=None, version_fn=None, snapshot_fn=None):
    """Run (or continue) a batch. Returns the batch record that is also written to batch.json."""
    runner = runner or run_one
    version_fn = version_fn or claude_version
    snapshot_fn = snapshot_fn or repo_snapshot
    batch_dir = os.path.join(cfg["results_root"], cfg["batch"])
    os.makedirs(batch_dir, exist_ok=True)
    record_path = os.path.join(batch_dir, "batch.json")
    record = {"invocations": []}
    if os.path.exists(record_path):
        with open(record_path, encoding="utf-8") as fh:
            record = json.load(fh)
        record.setdefault("invocations", [])
    inv = {"started": datetime.datetime.now().isoformat(timespec="seconds"), "version_start": version_fn(cfg),
           "version_end": None, "runs_executed": 0, "stop_reason": "completed"}
    record["invocations"].append(inv)
    record.update({"config": cfg, "python": sys.version.split()[0], "claude_version": inv["version_start"]})
    done = finished_runs(batch_dir)
    guard_before = snapshot_fn()
    skipped_budget = []
    executed = 0
    t_start = time.time()
    try:
        for task_id, condition, rep in build_plan(cfg):
            if cfg.get("max_wall_s") and time.time() - t_start > cfg["max_wall_s"]:
                log("max_wall_s (%ss) reached; stopping so the caller can resume (finished runs are skipped)" % cfg["max_wall_s"])
                inv["stop_reason"] = "max_wall_s"
                break
            if (task_id, condition, rep) in done:
                log("skip %s/%s/r%d (already done)" % (task_id, condition, rep))
                continue
            if cfg.get("max_runs") is not None and executed >= cfg["max_runs"]:
                log("max_runs (%d) reached; stopping so the caller can resume (finished runs are skipped)" % cfg["max_runs"])
                inv["stop_reason"] = "max_runs"
                break
            spend_now = batch_spend(batch_dir)
            worst_case = worst_case_run_cost(cfg, condition)
            if spend_now >= cfg["budget_usd"] or (worst_case and spend_now + worst_case > cfg["budget_usd"]):
                skipped_budget.append((task_id, condition, rep))
                continue
            executed += 1
            inv["runs_executed"] = executed
            run_id, stopped = None, None
            try:
                res = runner(cfg, batch_dir, task_id, condition, rep)
                run_id = res.get("run_id") if isinstance(res, dict) else None
            except BatchStop as stop:
                run_id, stopped = stop.run_id, stop
            changed = snapshot_diff(guard_before, snapshot_fn())
            if changed:
                mark_repo_modified(batch_dir, run_id, changed)
                inv["stop_reason"] = "repo_modified"
                inv["stopped_run"] = run_id
                inv["repo_modified_paths"] = changed
                log("REPO MODIFIED during run %s: %s; stopping the batch, nothing is reverted" % (run_id, ", ".join(changed)))
                break
            if stopped:
                raise stopped
    except BatchStop as stop:
        inv["stop_reason"] = stop.status
        inv["stopped_run"] = stop.run_id
        log("batch stopped: %s" % stop)
    inv["version_end"] = version_fn(cfg)
    record["instruction_valid"] = instruction_valid(batch_dir)
    record["version_valid"] = version_valid(record["invocations"])
    if not record["version_valid"]:
        log("claude version changed during the batch (%s -> %s): the batch is INVALID" % (inv["version_start"], inv["version_end"]))
    if skipped_budget:
        log("budget $%.2f reached (spent $%.4f); not run: %s" % (
            cfg["budget_usd"], batch_spend(batch_dir), skipped_budget))
    with open(record_path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2)
    log("batch %s finished, total spend $%.4f, stop_reason %s, version_valid %s" % (
        cfg["batch"], batch_spend(batch_dir), inv["stop_reason"], record["version_valid"]))
    return record


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    execute(load_config(sys.argv[1]))


if __name__ == "__main__":
    main()
