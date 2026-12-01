"""Copy the shared design system (design/ds.css, design/ds.js) into each add-on that uses it.

Home Assistant and the GitHub Actions build use each add-on's own folder as the Docker build context, so an add-on
can only ship files that are inside its folder. The shared files are therefore copied in (vendored) and committed
with the add-on, and a change to them reaches an add-on only when that add-on is synced, bumped and released.

    python scripts/sync_design.py                  copy into every add-on listed in design/adopters.json
    python scripts/sync_design.py house_projects   copy into one add-on
    python scripts/sync_design.py --check          report, change nothing (used by CI)

--check fails when a copy is missing, when a copy says it is the current version but differs from design/ (someone
edited the copy), or when a copy claims a version newer than design/. A copy on an older version is only reported:
that add-on picks up the new version at its next release.
"""
import json
import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DESIGN = ROOT / "design"
FILES = ("ds.css", "ds.js")
VERSION_RE = re.compile(rb"Add-on design system (\d+)\.(\d+)\.(\d+)")


def version_of(data: bytes):
    m = VERSION_RE.search(data[:400])
    return tuple(int(x) for x in m.groups()) if m else None


def fmt(v):
    return ".".join(map(str, v)) if v else "no version"


def normalise(data: bytes) -> bytes:
    """Compare text, not line endings (a Windows checkout has CRLF, CI has LF)."""
    return data.replace(b"\r\n", b"\n")


def adopters():
    return json.loads((DESIGN / "adopters.json").read_text(encoding="utf-8"))


def main(argv):
    check = "--check" in argv
    only = [a for a in argv if not a.startswith("-")]
    source = {name: (DESIGN / name).read_bytes() for name in FILES}
    versions = {name: version_of(data) for name, data in source.items()}
    if len(set(versions.values())) != 1 or None in versions.values():
        print(f"design/: ds.css and ds.js must carry the same version header ({versions}).")
        return 1
    current = versions[FILES[0]]
    assert current is not None

    targets = adopters()
    unknown = [a for a in only if a not in targets]
    if unknown:
        print(f"Not in design/adopters.json: {', '.join(unknown)}")
        return 1

    problems, behind = [], []
    for addon, rel in targets.items():
        if only and addon not in only:
            continue
        folder = ROOT / addon / rel
        for name in FILES:
            dest = folder / name
            if not check:
                folder.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(DESIGN / name, dest)
                continue
            if not dest.exists():
                problems.append(f"{addon}: {rel}/{name} is missing (run scripts/sync_design.py {addon})")
                continue
            copy = dest.read_bytes()
            v = version_of(copy)
            if normalise(copy) == normalise(source[name]):
                continue
            if v is None:
                problems.append(f"{addon}: {rel}/{name} has no version header")
            elif v > current:
                problems.append(f"{addon}: {rel}/{name} says {fmt(v)}, newer than design/ ({fmt(current)})")
            elif v == current:
                problems.append(f"{addon}: {rel}/{name} was edited by hand (same version {fmt(v)} as design/, different content)")
            else:
                behind.append(f"{addon}: {rel}/{name} is on {fmt(v)}, design/ is {fmt(current)}")
        if not check:
            print(f"{addon}: copied design system {fmt(current)} into {rel}/")

    if check:
        for line in behind:
            print("behind  " + line)
        for line in problems:
            print("ERROR   " + line)
        if not problems:
            print(f"Design system {fmt(current)}: every copy is current or on an older release.")
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
