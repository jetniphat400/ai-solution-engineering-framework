"""Per-child instruction-file exclusion, shared by the benchmark runner and the hook integration tests.

Child projects below the repository root would otherwise load the repository's own CLAUDE.md, AGENTS.md import and
.claude/rules (proven in S1-4a Step 0). exclusion_settings() writes a --settings file for the child with
  - claudeMdExcludes: absolute glob patterns derived from the repo root (docs: code.claude.com/docs/en/memory.md,
    "Exclude specific CLAUDE.md files": "Patterns are matched against absolute file paths using glob syntax"), and
  - an InstructionsLoaded hook that writes one file [file_path, memory_type, load_reason] per loaded instruction file
    into a per-run log directory, so a run can prove which files it saw.
Standard library only.
"""
import json
import os
import sys

sys.dont_write_bytecode = True

# Every logger invocation writes its OWN small file in the per-run log directory (argv[1]): written as <name>.tmp, then
# renamed to <name>. Concurrent InstructionsLoaded hooks therefore never share a file, so writes cannot interleave
# (S1-5b-h evidence: the old shared append log was corrupted by overlapping hooks).
LOGGER_CODE = ("import json,os,sys,time;d=json.load(sys.stdin);dr=sys.argv[1];os.makedirs(dr,exist_ok=True);"
               "p=os.path.join(dr,'e-%d-%d.json'%(os.getpid(),time.time_ns()));f=open(p+'.tmp','w',encoding='utf-8');"
               "f.write(json.dumps([d.get('file_path'),d.get('memory_type'),d.get('load_reason')]));f.close();os.replace(p+'.tmp',p)")


def exclusion_patterns(repo_root):
    root = os.path.realpath(repo_root).replace("\\", "/").rstrip("/")
    return [root + "/CLAUDE.md", root + "/AGENTS.md", root + "/CLAUDE.local.md", root + "/.claude/rules/**"]


def exclusion_settings(repo_root, out_path, loaded_log, exclude=True, env=None):
    """Write the per-child --settings file and return its record.

    exclude=True adds claudeMdExcludes for the repo's CLAUDE.md, AGENTS.md, CLAUDE.local.md and .claude/rules/**
    (absolute patterns with forward slashes, derived from repo_root). Always adds an InstructionsLoaded hook that writes one file
    [file_path, memory_type, load_reason] per call into the directory loaded_log. exclude=False is only for a control run.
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


def read_loaded(loaded_log):
    """(entries, problems): every valid [file_path, memory_type, load_reason] written into the log directory, merged,
    and one problem string per file that could not be read. Never raises and never skips a bad file silently.
    A path that is a plain file is read as the legacy shared log (one JSON list per line)."""
    entries, problems = [], []
    if not loaded_log or not os.path.exists(loaded_log):
        return entries, problems

    def take(text, where):
        try:
            rec = json.loads(text)
        except ValueError as exc:
            problems.append("%s: not valid JSON (%s)" % (where, exc))
            return
        if not (isinstance(rec, list) and len(rec) == 3):
            problems.append("%s: not a [file_path, memory_type, load_reason] list" % where)
            return
        entries.append(tuple(rec))

    if os.path.isfile(loaded_log):
        try:
            with open(loaded_log, encoding="utf-8") as fh:
                lines = fh.read().split(chr(10))
        except (OSError, ValueError) as exc:
            return entries, ["%s: unreadable (%s)" % (os.path.basename(loaded_log), exc)]
        for n, line in enumerate(lines, 1):
            if line.strip():
                take(line, "%s line %d" % (os.path.basename(loaded_log), n))
        return entries, problems
    try:
        names = sorted(os.listdir(loaded_log))
    except OSError as exc:
        return entries, ["log directory unreadable (%s)" % exc]
    for name in names:
        path = os.path.join(loaded_log, name)
        if name.endswith(".tmp"):
            problems.append("%s: incomplete (a logger stopped between write and rename)" % name)
        elif not name.endswith(".json"):
            problems.append("%s: unexpected file in the log directory" % name)
        else:
            try:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
            except (OSError, ValueError) as exc:
                problems.append("%s: unreadable (%s)" % (name, exc))
                continue
            take(text, name)
    return entries, problems


def loaded_instruction_files(loaded_log):
    """[(path, memory_type, load_reason)] the child reported through the InstructionsLoaded hook (valid entries only;
    use read_loaded() to also see which files were unreadable)."""
    return read_loaded(loaded_log)[0]


def _under(path, base):
    return (os.path.normcase(os.path.realpath(path)) + os.sep).startswith(os.path.normcase(os.path.realpath(base)) + os.sep)


def repo_leaks(loaded, repo_root, own_dir):
    """Loaded instruction files under the repo root but not inside the child's own project (those are a leak)."""
    return [f for f in loaded if f[0] and _under(f[0], repo_root) and not _under(f[0], own_dir)]


def own_files(loaded, own_dir, name):
    """Loaded instruction files inside the child's own project whose file name is `name`."""
    return [f for f in loaded if f[0] and _under(f[0], own_dir) and os.path.basename(f[0]).lower() == name.lower()]
