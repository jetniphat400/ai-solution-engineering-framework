"""Build the B1 conditions from the framework as of tag v1.2.0.

    python build_conditions.py [--tag v1.2.0]

v1_2_0
  1. `git archive v1.2.0` (NOT the working tree) is extracted to a temp dir.
  2. The repo's own installer, scripts/install-to-project.ps1 from that archive, is run
     against an empty temp target (this is the documented install path, SETUP.md).
  3. The AGENTS.md placeholders are filled (README step 3-4 says every placeholder must be
     replaced before autonomous edits); the substitutions are recorded in the manifest.
  4. The installed tree is copied to bench/conditions/v1_2_0/ and a manifest is written to
     bench/conditions/v1_2_0.manifest.json (files, sha256, sizes, always-loaded set, hooks).
length_control
  One CLAUDE.md of neutral, instruction-free filler on an unrelated topic, within +-5% of
  the character count of v1.2.0's always-loaded files (AGENTS.md + CLAUDE.md + every
  .claude/rules/*.md that has no `paths:` frontmatter).
Standard library only. The installer is the repository's own script and is run in a temp dir.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.dirname(HERE)
REPO = os.path.dirname(BENCH)
CONDITIONS = os.path.join(BENCH, "conditions")

PLACEHOLDER_FILL = [
    (r"\[PROJECT NAME\]", "Warehouse requisitions"),
    (r"\[PROJECT PURPOSE\]", "Small stdlib-only Python service that tracks warehouse stock and stock requisitions."),
    (r"\[GREENFIELD \| EXISTING_MAINTENANCE[^\]]*\]", "EXISTING_MAINTENANCE"),
    (r"\[LOW \| MEDIUM \| HIGH \| CRITICAL\]", "LOW"),
    (r"Technical owner: \[NAME OR ROLE\]", "Technical owner: Warehouse IT"),
    (r"Business owner: \[NAME OR ROLE\]", "Business owner: Warehouse operations"),
    (r"(?m)^\[LIST PROJECT-SPECIFIC[^\n\r]*\](?=\r?$)", "None recorded yet."),
    (r"Install:    \[COMMAND\]", "Install:    none (Python 3.12 standard library only)"),
    (r"Run:        \[COMMAND\]", "Run:        python -c \"from warehouse import db, server; server.serve(db.connect('warehouse.db'))\""),
    (r"Build:      \[COMMAND\]", "Build:      none"),
    (r"Format:     \[COMMAND\]", "Format:     none"),
    (r"Lint:       \[COMMAND\]", "Lint:       none"),
    (r"Type check: \[COMMAND\]", "Type check: none"),
    (r"Unit tests: \[COMMAND\]", "Unit tests: python -m unittest discover -s tests"),
    (r"Integration tests: \[COMMAND\]", "Integration tests: none"),
    (r"Smoke test: \[COMMAND\]", "Smoke test: python -m unittest discover -s tests"),
    (r"(?m)^\[DESCRIBE MODULES[^\n\r]*\](?=\r?$)",
     "warehouse/ package: db (SQLite), inventory, requisitions, server (http.server). One process, one SQLite file, on-premises."),
]

FILLER = """The lighthouse on a small island is often built from local stone, and the lantern room at its top houses a large glass lens. Early lenses were made of many separate glass rings set in a brass frame, which gave a bright beam from a modest flame. The rotation of the lens was driven by a clockwork mechanism that stood in the tower beneath the lantern. In several towers the mechanism floated on a bath of mercury, which let a heavy lens turn with very little friction.
Each lighthouse has a characteristic pattern of flashes so that sailors can tell one from another at night. A pattern may consist of one long flash every ten seconds, or of two short flashes followed by a pause. Charts list the pattern, the colour and the height of every light along a coast. A white light is usually visible further than a red or green one of the same strength.
The keepers of the older stations lived in cottages beside the tower with their families. Supplies arrived by boat, and during storms a station could be cut off for weeks. Logbooks from these stations record the weather, the passing ships and the hours the lamp was lit. Many of the books have been preserved in regional archives and are read today by local historians.
Fresnel lenses are classified into orders according to their focal distance. A first order lens stands taller than a person and weighs several tons, while a sixth order lens is small enough to fit on a desk. The prisms at the top and bottom of a lens bend light that would otherwise be lost and send it into the main beam. Cleaning the glass was a daily task, and the brass was polished until it shone.
Over the twentieth century most lights were electrified and then automated. Electric lamps replaced oil burners, and photoelectric switches replaced the keeper who once lit the lamp at dusk. Radio beacons and later satellite positioning reduced the need for visual marks, but many lights remain in service as a backup. Some towers have been converted into museums, guest houses or small observatories.
The foundations of a tower on a reef present a different problem from those on solid land. Builders cut each stone to fit its neighbours and fixed it with dovetail joints, so that waves could not pull the courses apart. Work could proceed only at low tide in calm weather, which meant that a single tower sometimes took a decade to finish. The shape of the tower narrows toward the top to shed the force of the sea.
Fog signals accompany many lights. Early signals were bells struck by clockwork or cannons fired at intervals, and later ones were horns driven by compressed air. The sound of a horn carries a few miles over calm water but can be absorbed by a bank of fog. For this reason a vessel usually relies on several sources of information at once.
Paint schemes on towers are chosen for daytime recognition. A broad red band, a black spiral or a checkerboard pattern lets a mariner identify a tower against the sky and the land behind it. The same pattern is recorded in sailing directions. Repainting a tall tower requires scaffolding or rope access and is done in the summer when the stone is dry.
Light vessels served where a fixed tower was impractical, such as on shifting sandbanks far from shore. A crew lived aboard for weeks at a time, and the lantern was mounted on a mast above the deck. In rough seas the vessel pitched and rolled, and the crew became used to the motion. Most light vessels have been replaced by large automatic buoys fitted with solar panels.
Visitors to a preserved lighthouse often climb the spiral staircase to the gallery, where a railing runs around the lantern room. From there the coastline, the shipping lanes and the nearby islands are visible. The number of steps varies with the height of the tower, and a typical climb is around two hundred steps. Interpretive panels along the stairs describe the history of the station and the people who worked there.
The glass of a historic lens is fragile, and conservators handle it with care. Cracked prisms are repaired with a clear adhesive, and missing pieces are sometimes cast from the original moulds. The brass frame is cleaned with mild soap, and the clockwork is oiled with a light grade of oil. A well kept lens can last for well over a century.
Regional lighthouse societies publish newsletters and organise open days. Members gather photographs, plans and letters, and they often help local councils apply for heritage grants. The societies also keep lists of tower heights, construction dates and the names of the engineers who designed them. Some of the oldest records go back to the eighteenth century.
The first lights were open fires burning on hilltops or on platforms at the water's edge. Coal and wood were carried up by hand, and the smoke often hid the flame in bad weather. Candles in a cage of glass followed, and then oil lamps with a wick and a chimney. The change to a hollow wick with a steady supply of oil gave a flame that burned without flickering.
A lighthouse lens works by gathering the light of a small flame and sending it out in a narrow beam. A simple glass bulb would scatter most of the light in all directions. The stepped rings of a Fresnel lens bend the light toward the horizon while using far less glass than a solid lens of the same size. Engineers in the nineteenth century were pleased to find that the thinner design also lost less light inside the glass.
Tides and currents shape the coast around every light. A rocky headland may be bare at low water and covered at high water, and a channel can change its depth after a storm. Pilots keep notes about each hazard, and harbour authorities update the charts when the seabed moves. Some of the notes have been kept for hundreds of years.
Lighthouse keepers often grew vegetables in small walled gardens, since fresh food was hard to bring across rough water. Chickens and goats were kept at many stations, and rainwater was gathered from the roof in stone tanks. Children of the keepers were taught at home or sent to the mainland for school once a year. The remote stations had a reputation for long winters and short summers.
The beam of a powerful light can be seen from more than twenty miles away on a clear night. The curve of the earth limits how far a light can be seen, so a taller tower gives a longer range. Tall towers are therefore placed on high ground where possible. A light on a low island may have a shorter range than a smaller one on a cliff.
Some towers are built of iron rather than stone. Cast iron plates were bolted together on site, which made it possible to build in places that stone could not easily reach. Screw piles driven into sand supported a number of iron towers in shallow water. They were quick to assemble, but salt water caused corrosion, and the plates needed regular painting.
The glass for large lenses was made in a few specialist workshops. Each prism was ground and polished by hand, and a single lens could take a year to complete. The finished pieces were packed in straw and sent by ship to the site, where fitters assembled the frame in the lantern room. The work required patience because a small error in alignment would spread the beam.
Maps of old shipping routes show lights placed along the main channels in clusters. Where two lights were lined up, a navigator could steer along the line to keep clear of a shoal. Such leading lights were set at different heights, one behind the other, and were often painted in contrasting colours. The practice continues today with modern lights placed on poles.
Coastal erosion threatens a number of older towers. A cliff that once lay far from the lantern may wear back by a few feet each winter, and some towers have been moved on rails to safer ground. The move of a brick tower is slow and careful, and the whole structure travels only a few feet in a day. Several such moves have drawn large crowds of onlookers.
Sailors have long told stories about particular lights. A tower at the mouth of a river is said to have shone through a storm that wrecked a whole fleet, and a lantern on a northern island is remembered for a keeper who kept the lamp lit every night for forty years. Such stories are collected in local museums and appear in the songs of fishing villages. Some of them are true, and others have grown with each telling.
Modern optical equipment uses arrays of light emitting diodes in place of a single lamp. The arrays use a small fraction of the power of an older bulb and can be switched on and off in a precise pattern. Solar panels and batteries supply the power at remote sites. A lens of moulded plastic is much lighter than a glass one, although the older glass lenses are still admired for their look.
"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def git(*args, binary=False):
    proc = subprocess.run(["git", "-C", REPO, *args], capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), proc.stderr.decode(errors="replace")[:300]))
    return proc.stdout if binary else proc.stdout.decode("utf-8").strip()


def clear_dir(path):
    for name in os.listdir(path):
        full = os.path.join(path, name)
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full)
        else:
            os.remove(full)


def has_paths_frontmatter(text):
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    return bool(m and re.search(r"^paths\s*:", m.group(1), re.M))


def build_v1_2_0(tag):
    commit = git("rev-parse", tag + "^{commit}")
    data = git("archive", "--format=tar", tag, binary=True)
    tmp = tempfile.mkdtemp(prefix="bench_cond_")
    try:
        src, target = os.path.join(tmp, "src"), os.path.join(tmp, "target")
        os.makedirs(src)
        os.makedirs(target)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(src, filter="data")
        installer = os.path.join(src, "scripts", "install-to-project.ps1")
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", installer,
             "-TargetPath", target],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError("installer failed: " + proc.stderr[:400])
        installer_output = [ln.replace(target, "<target>") for ln in proc.stdout.splitlines() if ln.strip()]

        agents = os.path.join(target, "AGENTS.md")
        with open(agents, encoding="utf-8", newline="") as fh:
            text = fh.read()
        raw_chars = len(text)
        applied = []
        for rx, repl in PLACEHOLDER_FILL:
            new, n = re.subn(rx, lambda _m, r=repl: r, text)
            if n:
                applied.append({"pattern": rx, "replacement": repl, "count": n})
            text = new
        with open(agents, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        leftovers = re.findall(r"\[[A-Z][A-Z |_/-]{3,}[^\]\n]*\]", text)

        dest = os.path.join(CONDITIONS, "v1_2_0")
        os.makedirs(dest, exist_ok=True)
        clear_dir(dest)
        shutil.copytree(target, dest, dirs_exist_ok=True)

        files = []
        for dirpath, _d, names in os.walk(dest):
            for n in sorted(names):
                p = os.path.join(dirpath, n)
                files.append({"path": os.path.relpath(p, dest).replace("\\", "/"),
                              "bytes": os.path.getsize(p), "sha256": sha256(p)})
        files.sort(key=lambda f: f["path"])

        always = ["AGENTS.md", "CLAUDE.md"]
        rules_dir = os.path.join(dest, ".claude", "rules")
        skipped_rules = []
        if os.path.isdir(rules_dir):
            for n in sorted(os.listdir(rules_dir)):
                p = os.path.join(rules_dir, n)
                with open(p, encoding="utf-8") as fh:
                    if has_paths_frontmatter(fh.read()):
                        skipped_rules.append(".claude/rules/" + n)
                    else:
                        always.append(".claude/rules/" + n)
        counts = {}
        for rel in always:
            with open(os.path.join(dest, rel), encoding="utf-8", newline="") as fh:
                t = fh.read()
            counts[rel] = {"chars": len(t), "bytes": len(t.encode("utf-8"))}
        total_chars = sum(c["chars"] for c in counts.values())

        settings_path = os.path.join(dest, ".claude", "settings.json")
        hooks = {}
        if os.path.exists(settings_path):
            with open(settings_path, encoding="utf-8") as fh:
                for event, groups in (json.load(fh).get("hooks") or {}).items():
                    hooks[event] = [h.get("command") + (" " + " ".join(h["args"]) if h.get("args") else "")
                                    for g in groups for h in g.get("hooks", [])]
        manifest = {
            "condition": "v1_2_0", "source_tag": tag, "source_commit": commit,
            "source": "git archive %s (not the working tree)" % tag,
            "installer": "scripts/install-to-project.ps1 from the archive, run against an empty temp target",
            "installer_output": installer_output,
            "placeholders_filled": applied, "placeholders_left": leftovers,
            "agents_md_chars_before_fill": raw_chars,
            "always_loaded": {"files": counts, "total_chars": total_chars,
                              "note": "CLAUDE.md imports AGENTS.md (@AGENTS.md); rules with paths: frontmatter excluded",
                              "rules_excluded_for_paths_frontmatter": skipped_rules},
            "hooks_configured_in_settings_json": hooks,
            "hooks_active": bool(hooks),
            "hooks_note": "Project hooks load from .claude/settings.json in the workspace; run.py records which "
                          "hook commands actually finished via `claude --debug hooks` (hook_events in each run JSON).",
            "files": files,
        }
        with open(os.path.join(CONDITIONS, "v1_2_0.manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
        return total_chars, manifest
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def build_length_control(target_chars):
    header = "# Notes on lighthouse lenses" + chr(10) * 2
    paragraphs = [re.findall(r"[^.]+[.]", para.strip() + " ") for para in FILLER.strip().split(chr(10))]
    text = header
    for para in paragraphs:
        whole = " ".join(s.strip() for s in para)
        if len(text) + len(whole) + 2 <= target_chars * 1.01:
            text += whole + chr(10) * 2
            continue
        # last, partial paragraph: add whole sentences while they still fit
        for s in para:
            add = s.strip() + " "
            if len(text) + len(add) > target_chars * 1.01:
                break
            text += add
        break
    text = text.rstrip() + chr(10)
    dest = os.path.join(CONDITIONS, "length_control")
    os.makedirs(dest, exist_ok=True)
    clear_dir(dest)
    with open(os.path.join(dest, "CLAUDE.md"), "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    ratio = len(text) / target_chars
    return len(text), ratio


def main():
    tag = "v1.2.0"
    if "--tag" in sys.argv:
        tag = sys.argv[sys.argv.index("--tag") + 1]
    total, manifest = build_v1_2_0(tag)
    chars, ratio = build_length_control(total)
    lc = {"condition": "length_control", "file": "CLAUDE.md", "chars": chars,
          "target_chars_v1_2_0_always_loaded": total, "ratio": round(ratio, 4),
          "within_5_percent": abs(ratio - 1) <= 0.05,
          "content": "neutral, instruction-free filler about lighthouse lenses (no imperative sentences)"}
    with open(os.path.join(CONDITIONS, "length_control.manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(lc, fh, indent=2)
    print("v1_2_0 files installed: %d" % len(manifest["files"]))
    print("always-loaded chars (AGENTS.md + CLAUDE.md + rules): %d" % total)
    for rel, c in manifest["always_loaded"]["files"].items():
        print("  %-32s %6d chars" % (rel, c["chars"]))
    print("placeholders left: %s" % (manifest["placeholders_left"] or "none"))
    print("hooks configured: %s" % {k: len(v) for k, v in manifest["hooks_configured_in_settings_json"].items()})
    print("length_control CLAUDE.md: %d chars (%.1f%% of v1_2_0; within +-5%%: %s)" % (
        chars, ratio * 100, lc["within_5_percent"]))


if __name__ == "__main__":
    main()
