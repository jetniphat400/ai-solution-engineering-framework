"""Per-child instruction-file exclusion, shared by the benchmark runner and the hook integration tests.

Child projects below the repository root would otherwise load the repository's own CLAUDE.md, AGENTS.md import and
.claude/rules (proven in S1-4a Step 0). exclusion_settings() writes a --settings file for the child with
  - claudeMdExcludes: absolute glob patterns derived from the repo root (docs: code.claude.com/docs/en/memory.md,
    "Exclude specific CLAUDE.md files": "Patterns are matched against absolute file paths using glob syntax"), and
  - an InstructionsLoaded hook that appends [file_path, memory_type, load_reason] for every instruction file the
    child loads, so a run can prove which files it saw.
Standard library only.
"""
import json
import os
import sys

sys.dont_write_bytecode = True

LOGGER_CODE = ("import json,sys;d=json.load(sys.stdin);"
               "open(sys.argv[1],'a',encoding='utf-8').write(json.dumps([d.get('file_path'),d.get('memory_type'),d.get('load_reason')])+chr(10))")


def exclusion_patterns(repo_root):
    root = os.path.realpath(repo_root).replace("\\", "/").rstrip("/")
    return [root + "/CLAUDE.md", root + "/AGENTS.md", root + "/CLAUDE.local.md", root + "/.claude/rules/**"]


def exclusion_settings(repo_root, out_path, loaded_log, exclude=True, env=None):
    """Write the per-child --settings file and return its record.

    exclude=True adds claudeMdExcludes for the repo's CLAUDE.md, AGENTS.md, CLAUDE.local.md and .claude/rules/**
    (absolute patterns with forward slashes, derived from repo_root). Always adds an InstructionsLoaded hook that appends
    [file_path, memory_type, load_reason] to loaded_log. exclude=False is only for a control run.
    env: optional dict written to the settings "env" key (for example DISABLE_AUTOUPDATER)."""
    patterns = exclusion_patterns(repo_root)
    cfg = {"hooks": {"InstructionsLoaded": [{"hooks": [
        {"type": "command", "command": sys.executable, "args": ["-c", LOGGER_CODE, loaded_log]}]}]}}
    if exclude:
        cfg["claudeMdExcludes"] = patterns
    if env:
        cfg["env"] = dict(env)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(cfg, fh, indent=2)
    return {"settings": out_path, "applied": bool(exclude), "patterns": patterns if exclude else [], "loaded_log": loaded_log}


def loaded_instruction_files(loaded_log):
    """[(path, memory_type, load_reason)] the child reported through the InstructionsLoaded hook."""
    if not loaded_log or not os.path.exists(loaded_log):
        return []
    with open(loaded_log, encoding="utf-8") as fh:
        return [tuple(json.loads(x)) for x in fh.read().splitlines() if x.strip()]


def _under(path, base):
    return (os.path.normcase(os.path.realpath(path)) + os.sep).startswith(os.path.normcase(os.path.realpath(base)) + os.sep)


def repo_leaks(loaded, repo_root, own_dir):
    """Loaded instruction files under the repo root but not inside the child's own project (those are a leak)."""
    return [f for f in loaded if f[0] and _under(f[0], repo_root) and not _under(f[0], own_dir)]


def own_files(loaded, own_dir, name):
    """Loaded instruction files inside the child's own project whose file name is `name`."""
    return [f for f in loaded if f[0] and _under(f[0], own_dir) and os.path.basename(f[0]).lower() == name.lower()]
