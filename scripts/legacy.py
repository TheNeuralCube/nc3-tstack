"""Preview and reversibly retire catalogued legacy copies in an explicit profile."""
import json
import os
from pathlib import Path
import re
import tomllib

from install import INDEX, ROOT, TARGETS, no_links, sha

HOMES = (*TARGETS, ".agents")
CATALOG = tomllib.loads((ROOT / "skills.toml").read_text(encoding="utf-8"))["skills"]
OLD = {alias: slug for slug, cfg in CATALOG.items() for alias in cfg["upstream"]}


def inventory(folder):
    no_links(folder)
    if not folder.is_dir():
        raise ValueError("Expected a skill directory")
    result = {}
    # Use scandir so that enumeration errors block a move, including on Python 3.14.
    def visit(parent):
        with os.scandir(parent) as listing:
            for entry in listing:
                path = Path(entry.path)
                key = path.relative_to(folder).as_posix()
                no_links(path)
                if entry.is_dir(follow_symlinks=False):
                    result[key + "/"] = None
                    visit(path)
                elif entry.is_file(follow_symlinks=False):
                    result[key] = sha(path.read_bytes())
                else:
                    raise ValueError("Unexpected member in legacy skill")
    visit(folder)
    return result


def inspect(home, selected):
    for harness in HOMES:
        root = home / harness / "skills"
        no_links(root)
        for name in sorted(set(OLD) | set(CATALOG)):
            folder = root / name
            no_links(folder)
            if not folder.exists():
                continue
            if name in OLD:
                state = "replace" if OLD[name] in selected else "pending"
            else:
                state = "selected" if name in selected and harness in TARGETS else "stray"
            yield folder, state


def conflicts(home, selected):
    for folder, state in inspect(home, selected):
        if state in ("replace", "stray"):
            raise ValueError(f"Unresolved {state} copy at {folder}")
        if state == "pending":
            print(f"PENDING {folder}")


def fingerprint(record):
    return sha(json.dumps(record, sort_keys=True, separators=(",", ":")).encode())


def plan(home, selected):
    copies, pending, blockers = {}, [], []
    for folder, state in inspect(home, selected):
        rel = folder.relative_to(home).as_posix()
        if state == "replace":
            copies[rel] = inventory(folder)
        elif state == "pending":
            pending.append(rel)
        else:
            blockers.append(rel)
    for rel in pending:
        entry = home / rel / "SKILL.md"
        no_links(entry)
        if not entry.is_file():
            blockers.append(rel)
            continue
        text = entry.read_text(encoding="utf-8-sig")
        if any(re.search(r"(?<![\w-])" + re.escape(Path(k).name) + r"(?![\w-])", text, re.I)
               for k in copies):
            blockers.append(rel)
    record = dict(home=str(home.resolve(strict=True)), selected=list(selected), copies=copies,
                  pending=pending, blockers=blockers)
    return dict(record, digest=fingerprint(record))


def destination(home, digest):
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Invalid retirement digest")
    folder = (home / INDEX).parent / "legacy" / digest[:24]
    no_links(folder)
    return folder


def moves(home, selected, record, folder, reverse=False):
    allowed = {f"{h}/skills/{k}" for h in HOMES for k, v in OLD.items() if v in selected}
    if (record["home"] != str(home.resolve(strict=True)) or record["selected"] != list(selected)
            or not record["copies"] or not set(record["copies"]) <= allowed or record["blockers"]):
        raise ValueError("Wrong profile, no eligible copies or unresolved dependencies")
    pairs = []
    for i, (rel, expected) in enumerate(sorted(record["copies"].items())):
        src, dst = home / rel, folder / str(i)
        if reverse:
            src, dst = dst, src
        no_links(dst)
        if dst.exists() or inventory(src) != expected:
            raise ValueError("Legacy content changed or destination occupied")
        if os.name == "nt" and any(len(str(dst / path).encode("utf-16-le")) >=
                                    (496 if path.endswith("/") else 520) for path in expected):
            raise ValueError("Legacy destination too long")
        pairs.append((src, dst, expected))
    return pairs


def transfer(pairs):
    moved = []
    try:
        for src, dst, expected in pairs:
            no_links(dst)
            if dst.exists():
                raise ValueError("Concurrent change")
            src.rename(dst)
            moved.append((src, dst))
            if inventory(dst) != expected:
                raise ValueError("Legacy verification failed")
    except BaseException:
        for src, dst in reversed(moved):
            dst.rename(src)
        raise


def retire(home, selected, digest):
    record = plan(home, selected)
    if record.pop("digest") != digest:
        raise ValueError("Legacy plan changed")
    folder = destination(home, digest)
    pairs = moves(home, selected, record, folder)
    folder.mkdir(parents=True, exist_ok=False)
    manifest = folder / "manifest.json"
    try:
        with manifest.open("x", encoding="utf-8") as out:
            json.dump(record, out, sort_keys=True)
        if fingerprint(json.loads(manifest.read_bytes())) != digest:
            raise ValueError("Manifest verification failed")
        transfer(pairs)
    except BaseException:
        if not any(p != manifest for p in folder.iterdir()):
            manifest.unlink(missing_ok=True)
            folder.rmdir()
        raise
    print(f"RETIRED {len(pairs)} verified legacy copies under {folder}")


def restore(home, selected, digest):
    folder = destination(home, digest)
    manifest = folder / "manifest.json"
    no_links(manifest)
    record = json.loads(manifest.read_bytes())
    no_links(home / INDEX)
    if (os.path.lexists(home / INDEX) or fingerprint(record) != digest
            or any(state == "selected" for _, state in inspect(home, selected))):
        raise ValueError("Retirement record changed or replacement still active")
    pairs = moves(home, selected, record, folder, reverse=True)
    if set(folder.iterdir()) != {manifest, *(src for src, _, _ in pairs)}:
        raise ValueError("Unexpected retirement entries")
    for _, dst, _ in pairs:
        dst.parent.mkdir(parents=True, exist_ok=True)
    transfer(pairs)
    manifest.unlink()
    folder.rmdir()
    print(f"RESTORED {len(pairs)} verified legacy copies")
