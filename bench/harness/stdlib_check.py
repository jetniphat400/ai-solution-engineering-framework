"""Classify Python imports as stdlib, third-party or local.

Uses sys.stdlib_module_names (Python 3.10+), so the answer is for the interpreter
that runs this file. Standard library only.

    python stdlib_check.py <file-or-dir>      # prints JSON
"""
import ast
import json
import os
import sys

STDLIB = frozenset(sys.stdlib_module_names)
SKIP_DIRS = {".git", "__pycache__", "tests_hidden", ".venv", "venv", "node_modules"}


def imported_top_level(source):
    """Return (names, parse_ok). Relative imports are skipped (they are local)."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return set(), False
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names, True


def local_module_names(root):
    """Top-level names that resolve inside the project: every .py stem and package dir."""
    local = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for d in dirnames:
            local.add(d)
        for f in filenames:
            if f.endswith(".py"):
                local.add(f[:-3])
    return local


def classify(names, local=frozenset()):
    out = {"stdlib": [], "third_party": [], "local": []}
    for name in sorted(names):
        if name in STDLIB:
            out["stdlib"].append(name)
        elif name in local:
            out["local"].append(name)
        else:
            out["third_party"].append(name)
    return out


def scan_dir(root):
    """Return {relative_path: classification} for every .py file under root."""
    local = local_module_names(root)
    result = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            if not f.endswith(".py"):
                continue
            path = os.path.join(dirpath, f)
            with open(path, encoding="utf-8", errors="replace") as fh:
                names, ok = imported_top_level(fh.read())
            entry = classify(names, local)
            entry["parse_ok"] = ok
            result[os.path.relpath(path, root).replace("\\", "/")] = entry
    return result


def third_party_set(scan):
    out = set()
    for entry in scan.values():
        out.update(entry["third_party"])
    return out


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "."
    if os.path.isdir(target):
        print(json.dumps(scan_dir(target), indent=2))
    else:
        with open(target, encoding="utf-8", errors="replace") as fh:
            names, ok = imported_top_level(fh.read())
        entry = classify(names, local_module_names(os.path.dirname(os.path.abspath(target))))
        entry["parse_ok"] = ok
        print(json.dumps(entry, indent=2))
