"""Package or install only the rebuilt council pair, with a local content pin and rollback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import tomllib
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
TARGETS = (".codex", ".claude")
PAIR = ("nc3-delivery-review-council-skill", "nc3-delivery-architecture-council-skill")
INDEX = ".nc3-tstack/installed.json"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def no_links(path):
    for p in (path, *path.parents):
        if p.is_symlink() or (os.path.lexists(p) and getattr(p.lstat(), "st_file_attributes", 0)
                              & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(f"Refusing to traverse a linked installation path: {p}")


def members(folder, source=False):
    no_links(folder)
    if not folder.is_dir():
        raise ValueError(f"Missing skill: {folder}")
    result = {}
    for item in sorted(folder.rglob("*")):
        no_links(item)
        rel = item.relative_to(folder)
        if "__pycache__" in rel.parts and item.suffix == ".pyc":
            continue
        if item.is_dir():
            continue
        if source and rel.parent.as_posix() == "scripts" and rel.name.startswith("test_"):
            continue
        if not item.is_file() or item.name.startswith("."):
            raise ValueError(f"Unexpected member: {item}")
        result[rel.as_posix()] = item.read_bytes()
    if "SKILL.md" not in result:
        raise ValueError(f"No skill entry in {folder}")
    return result


def payload():
    cfg = tomllib.loads((ROOT / "skills.toml").read_text(encoding="utf-8"))
    files = {}
    for name in PAIR:
        meta = cfg["skills"][name]
        if meta["status"] != "rebuilt" or not set(meta["requires"]).issubset(PAIR):
            raise ValueError(f"Unresolved dependencies for {name}")
        body = members(ROOT / "skills" / name, source=True)
        unexpected = set(body).symmetric_difference(meta["runtime"])
        if unexpected:
            raise ValueError(f"Runtime inventory mismatch for {name}: {sorted(unexpected)}")
        entry = body["SKILL.md"].decode("utf-8")
        if f"name: {name}\n" not in entry or f"nc3-tstack {meta['job']} {cfg['version']}" not in entry:
            raise ValueError("Bad name or version stamp")
        files[name] = body
    return cfg["version"], files


def hashes(files):
    return {k: sha(v) for k, v in files.items()}


def manifest(version, files):
    groups = {name: hashes(entries) for name, entries in files.items()}
    pin = sha(json.dumps(groups, sort_keys=True, separators=(",", ":")).encode())
    return dict(schema="nc3-councils-install/1", version=version, pin=pin, homes=list(TARGETS), files=groups)


def archive(path):
    version, files = payload()
    meta = manifest(version, files)
    items = {f"skills/{name}/{rel}": data for name, group in files.items() for rel, data in group.items()}
    items["manifest.json"] = (json.dumps(meta, indent=2) + "\n").encode()
    with ZipFile(path, "x") as z:
        for name, data in sorted(items.items()):
            info = ZipInfo(name)
            info.compress_type = ZIP_DEFLATED
            z.writestr(info, data)
    with ZipFile(path) as z:
        if z.testzip() or sorted(z.namelist()) != sorted(items) or any(z.read(k) != v for k,v in items.items()):
            raise ValueError("Package verification failed")
    print(f"PACKAGE {path} sha256={sha(path.read_bytes())} pin={meta['pin']}")


def targets(home):
    for sub in TARGETS:
        for name in PAIR:
            folder = home / sub / "skills" / name
            no_links(folder)
            yield name, folder


def check(home, expected=None):
    index = home / INDEX
    no_links(index)
    if not index.is_file():
        raise ValueError(f"No council pin at {index}")
    meta = json.loads(index.read_bytes())
    if (meta.get("schema") != "nc3-councils-install/1" or meta.get("homes") != list(TARGETS)
            or set(meta.get("files", {})) != set(PAIR)):
        raise ValueError("Unexpected install manifest, leaving it untouched")
    if expected and expected != meta:
        raise ValueError("Different pin already exists. No files replaced")
    if sha(json.dumps(meta["files"], sort_keys=True, separators=(",", ":")).encode()) != meta["pin"]:
        raise ValueError("Install manifest changed")
    for name, folder in targets(home):
        found = hashes(members(folder))
        if found != meta["files"][name]:
            paths = sorted(k for k in set(found) | set(meta["files"][name])
                           if found.get(k) != meta["files"][name].get(k))
            raise ValueError(f"Drift at {folder}: {paths}")
        print(f"VERIFIED {folder} ({len(found)} files)")
    print(f"PIN {meta['pin']} v{meta['version']}")
    return meta


def install(home, pin):
    version, files = payload()
    meta = manifest(version, files)
    if pin != meta["pin"]:
        raise ValueError("Source has changed since packaging. Rebuild and verify the pin")
    index = home / INDEX
    no_links(index)
    if index.exists():
        return check(home, meta)
    destinations = list(targets(home))
    for _, dest in destinations:
        if dest.exists():
            raise ValueError(f"Already exists, nothing changed: {dest}")
    staged, done = [], []
    index.parent.mkdir(parents=True, exist_ok=True)
    # Same-volume staging. If a rename fails, put our copies back into staging.
    with tempfile.TemporaryDirectory(dir=index.parent, prefix="councils-") as tmp:
        root = Path(tmp)
        for i, (name, dest) in enumerate(destinations):
            dest.parent.mkdir(parents=True, exist_ok=True)
            stage = root / str(i)
            for rel, data in files[name].items():
                out = stage / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
            if hashes(members(stage)) != meta["files"][name]:
                raise ValueError(f"Staging failed: {name}")
            staged.append((stage, dest))
        receipt = root / "installed.json"
        receipt.write_bytes((json.dumps(meta, indent=2) + "\n").encode())
        try:
            for stage, dest in [*staged, (receipt, index)]:
                if dest.exists():
                    raise ValueError(f"Concurrent installation: {dest}")
                stage.rename(dest)
                done.append((stage, dest))
            check(home, meta)
        except BaseException:
            for stage, dest in reversed(done):
                if dest == index or hashes(members(dest)) == meta["files"][dest.name]:
                    dest.rename(stage)
            raise


def retirement_folder(home, pin):
    root = (home / INDEX).parent / "retired"
    if os.name != "nt":
        return root / pin
    # A directory rename can succeed even when its children become unreadable.
    # Include untracked cache files and empty directories that move with the tree.
    entries = [(item.relative_to(home), item.is_dir())
               for _, folder in targets(home) for item in folder.rglob("*")]
    for key in (pin, pin[:24]):
        dest = root / key
        if all(len(str((dest / rel).absolute()).encode("utf-16-le")) // 2 < (248 if directory else 260)
               for rel, directory in entries):
            return dest
    raise ValueError("Windows retirement paths too long, nothing moved")


def retire(home):
    meta = check(home)
    index = home / INDEX
    retired = retirement_folder(home, meta["pin"])
    no_links(retired)
    if retired.exists():
        raise ValueError("Retirement already exists for this pin. Preserve it separately before retiring again.")
    retired.mkdir(parents=True, exist_ok=False)
    moved = []
    parents = set()
    try:
        for name, dest in targets(home):
            restore = retired / dest.relative_to(home)
            restore.parent.mkdir(parents=True, exist_ok=True)
            parents.add(restore.parent)
            dest.rename(restore)
            moved.append((dest, restore))
            if hashes(members(restore)) != meta["files"][name]:
                raise ValueError(f"Retirement verification failed: {restore}")
        receipt = retired / "installed.json"
        index.rename(receipt)
        moved.append((index, receipt))
        if json.loads(receipt.read_bytes()) != meta:
            raise ValueError("Retirement receipt changed")
    except BaseException:
        for dest, restore in reversed(moved):
            restore.rename(dest)
        # Only remove empty directories from this attempt so a retry can succeed.
        for parent in parents:
            parent.rmdir()
            parent.parent.rmdir()
        retired.rmdir()
        raise
    print(f"RETIRED {retired}")
    return retired


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--package", type=Path)
    mode.add_argument("--show-pin", action="store_true")
    mode.add_argument("--pin", help="install this exact locally packaged content digest")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--uninstall", action="store_true", help="move only verified copies to local retirement")
    parser.add_argument("--home", type=Path, default=Path.home())
    args = parser.parse_args()
    home = args.home.absolute()
    if args.package:
        archive(args.package)
    elif args.show_pin:
        print(manifest(*payload())["pin"])
    elif args.check:
        check(home)
    elif args.uninstall:
        retire(home)
    else:
        install(home, args.pin)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, OSError, ValueError) as exc:
        sys.exit(f"ERROR: {exc}")
