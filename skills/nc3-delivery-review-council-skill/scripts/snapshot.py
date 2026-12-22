"""Pin review material without modifying the checkout. Python 3.11+, Git only for repositories."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, obj):
    with Path(path).open("x", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def plain(path):
    return not (path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0)
                & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def inside(root, name):
    p = PurePosixPath(name)
    if not p.parts or p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name:
        raise ValueError(f"Expected relative path: {name!r}")
    path = root
    for part in p.parts:
        path /= part
        if os.path.lexists(path) and not plain(path):
            raise ValueError(f"Refusing a linked path: {path}")
    return path


def walk(root):
    for d, dirs, files in os.walk(root, onerror=lambda e: (_ for _ in ()).throw(e)):
        for name in dirs + files:
            path = Path(d) / name
            if not plain(path):
                raise ValueError(f"Refusing a linked path: {path}")
            if name == ".git":
                raise ValueError("Name the repository root or restrict the file list")
        for name in files:
            yield (Path(d) / name).relative_to(root).as_posix()


def git(repo, *args, data=b"", codes=(0,)):
    exe = shutil.which("git")
    if not exe:
        raise ValueError("Git is required for repository snapshots")
    p = subprocess.run([exe, "--no-optional-locks", "--literal-pathspecs", "-C", str(repo), *args],
                       input=data, capture_output=True)
    if p.returncode not in codes:
        raise ValueError(p.stderr.decode("utf-8", "replace").strip() or f"Git failed: {args[0]}")
    return p.stdout


def commit(repo, rev):
    if not re.fullmatch(r"[a-fA-F0-9]{7,64}|HEAD", rev):
        raise ValueError("Supply a commit SHA")
    return git(repo, "rev-parse", "--verify", rev + "^{commit}").decode().strip()


def paths(blob):
    return {p.decode("utf-8") for p in blob.split(b"\0") if p}


def entries(data):
    result = {}
    for row in data.split(b"\0"):
        if not row:
            continue
        info, name = row.split(b"\t", 1)
        mode, kind, oid = info.decode().split()
        if kind != "blob":
            raise ValueError("Review submodules separately")
        result[name.decode("utf-8")] = {"mode": mode, "blob": oid}
    return result


def tree(repo, rev):
    return entries(git(repo, "ls-tree", "-rz", rev))


def index_modes(repo):
    modes = {}
    for row in git(repo, "ls-files", "--stage", "-z").split(b"\0"):
        if not row:
            continue
        info, name = row.split(b"\t", 1)
        mode, _, stage = info.decode().split()
        if stage != "0":
            raise ValueError("Resolve the index conflict before reviewing")
        modes[name.decode("utf-8")] = mode
    return modes


def plain_blobs(root, names):
    """Identify paths that need no conversion beyond line endings."""
    if len(names) < 4:
        return set(), None
    fmt = git(root, "rev-parse", "--show-object-format").decode().strip()
    if fmt not in ("sha1", "sha256"):
        return set(), None
    paths_in = b"".join(name.encode() + b"\0" for name in names)
    attrs = git(root, "check-attr", "-z", "--all", "--stdin", data=paths_in)
    rows = attrs.split(b"\0")
    if rows[-1] or (len(rows) - 1) % 3:
        raise ValueError("Unexpected Git attribute output")
    # Text and eol rules cannot alter bytes without CR on the way into Git.
    # Keep the path-aware Git fallback for filters, encodings and Id expansion.
    conversions = {b"filter", b"ident", b"working-tree-encoding"}
    converted = {rows[i].decode() for i in range(0, len(rows) - 1, 3) if rows[i + 1] in conversions}
    return names - converted, fmt


def blob_id(root, name, data, plain_names, fmt):
    # Feed Git the captured bytes whenever conversion is possible.
    if name not in plain_names or b"\r" in data:
        return git(root, "hash-object", f"--path={name}", "--stdin", data=data).decode().strip()
    blob = hashlib.new(fmt, usedforsecurity=False)
    blob.update(f"blob {len(data)}\0".encode("ascii"))
    blob.update(data)
    return blob.hexdigest()


def capture(root, selected, base, out=None):
    repo = (root / ".git").exists()
    files, changed, previous, modes, untracked = {}, {}, {}, {}, set()
    head = None
    diff = b""
    if repo:
        head = git(root, "rev-parse", "--verify", "--quiet", "HEAD", codes=(0, 1)).decode().strip() or None
        base = commit(root, base) if base else head
        if base:
            previous = tree(root, base)
        modes = index_modes(root)
        names = paths(git(root, "ls-files", "-co", "--exclude-standard", "-z"))
        untracked = names - modes.keys()
    else:
        if base:
            raise ValueError("A base requires a Git repository")
        names = set(selected) if selected else set(walk(root))
    if selected:
        for name in selected:
            inside(root, name)
            if name not in names and name not in previous:
                raise ValueError(f"Missing, ignored or untracked scope entry: {name}")
        names.intersection_update(selected)
        previous = {k: v for k, v in previous.items() if k in selected}
    if repo:
        plain_names, fmt = plain_blobs(root, names)
        filemode = (os.name != "nt" and
                    git(root, "config", "--bool", "core.filemode", codes=(0, 1)).strip() == b"true")
    for name in sorted(names):
        path = inside(root, name)
        if not path.exists() and name in modes:
            continue
        if not path.is_file() or ".git" in PurePosixPath(name).parts:
            raise ValueError(f"Expected a regular review file: {name}")
        data = path.read_bytes()
        record = {"sha256": digest(data), "bytes": len(data)}
        if repo:
            mode = modes.get(name, "100644")
            if mode not in ("100644", "100755"):
                raise ValueError(f"Unsupported Git mode {mode} for {name}")
            if filemode:
                mode = "100755" if path.stat().st_mode & stat.S_IXUSR else "100644"
            oid = blob_id(root, name, data, plain_names, fmt)
            item = dict(blob=oid, mode=mode)
            record.update(item)
            if previous.get(name) != item:
                changed[name] = item
        files[name] = record
        if out:
            target = inside(out / "tree", name)
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(data)
            if record.get("mode") == "100755":
                target.chmod(0o755)
    if not files and not previous:
        raise ValueError("No material to review")
    if repo:
        for name in sorted(previous.keys() - files.keys()):
            changed[name] = None
        options = ["--no-ext-diff", "--no-textconv", "--no-renames", "--binary", "--no-color"]
        before = base or git(root, "hash-object", "-t", "tree", "--stdin").decode().strip()
        chunks = [git(root, "diff", *options, before, "--", *selected)]
        for name in sorted(untracked & files.keys()):
            chunks.append(git(root, "diff", "--no-index", *options, "--", "/dev/null", name, codes=(0, 1)))
        diff = b"".join(chunks)
        if out:
            (out / "change.diff").write_bytes(diff)
    return dict(schema="review-snapshot/1", source=str(root), git=repo, head=head,
                base=base, selected=selected, files=files, changed=changed,
                diff_sha256=digest(diff) if repo else None)


def take(src, dest, base=None, files=None):
    root, dest = Path(src).resolve(strict=True), Path(dest).resolve()
    if not root.is_dir() or dest.is_relative_to(root):
        raise ValueError("Use a source directory and a new destination outside the source")
    selected = sorted(set(Path(p).as_posix() for p in files or []))
    dest.mkdir(parents=True, exist_ok=False)
    try:
        (dest / "tree").mkdir()
        data = capture(root, selected, base, dest)
        data["manifest_sha256"] = fingerprint(data)
        save(dest / "manifest.json", data)
        verify(dest)
        return data
    except BaseException:
        # Only the new, previously absent destination belongs to this call.
        shutil.rmtree(dest)
        raise


def checked_manifest(file):
    data = read(file)
    seal = data.pop("manifest_sha256")
    if data.get("schema") != "review-snapshot/1" or seal != fingerprint(data):
        raise ValueError("Manifest changed")
    data["manifest_sha256"] = seal
    return data


def verify(dest, *, source=True, expected=None):
    dest = Path(dest).resolve(strict=True)
    data = checked_manifest(dest / "manifest.json")
    if expected and data["manifest_sha256"] != expected:
        raise ValueError("Snapshot differs from the pinned round")
    inventory = {f"tree/{k}": v["sha256"] for k, v in data["files"].items()}
    if data["git"]:
        inventory["change.diff"] = data["diff_sha256"]
    if set(walk(dest)) != set(inventory) | {"manifest.json"}:
        raise ValueError("Snapshot membership changed")
    for name, h in inventory.items():
        if digest(inside(dest, name).read_bytes()) != h:
            raise ValueError(f"Snapshot changed: {name}")
    if source:
        live = capture(Path(data["source"]), data["selected"], data["base"])
        if fingerprint(live) != data["manifest_sha256"]:
            raise ValueError("Source changed during review")
    return data


def pr_check(manifest, repo, base, head):
    data = checked_manifest(manifest)
    repo = Path(repo or data["source"]).resolve(strict=True)
    if not data["git"] or not data["base"] or repo != Path(data["source"]):
        raise ValueError("Wrong repository or no base")
    base, head = commit(repo, base), commit(repo, head)
    merge_base = git(repo, "merge-base", base, head).decode().strip()
    if merge_base != data["base"]:
        raise ValueError("PR merge base differs from review")
    names = paths(git(repo, "diff", "--no-renames", "--name-only", "-z", f"{base}...{head}"))
    current = tree(repo, head)
    if {n: current.get(n) for n in names} != data["changed"]:
        raise ValueError("PR path set, modes, or filtered blobs differ from review")
    return data["manifest_sha256"]


def find(runs, repo, base, head):
    for verdict_file in sorted(Path(runs).glob("*/review/verdict.json"), reverse=True):
        try:
            verdict = read(verdict_file)
            if verdict["verdict"] != "APPROVE":
                continue
            manifest = verdict_file.with_name("manifest.json")
            h = pr_check(manifest, repo, base, head)
            if h == verdict["manifest_sha256"]:
                return verdict_file
        except (ValueError, KeyError, OSError):
            continue
    raise ValueError("No matching approval")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("take")
    t.add_argument("src")
    t.add_argument("dest")
    t.add_argument("--files", nargs="+")
    t.add_argument("--base")
    v = sub.add_parser("verify")
    v.add_argument("dest")
    v.add_argument("--snapshot-only", action="store_true")
    v.add_argument("--expected")
    c = sub.add_parser("pr-check")
    c.add_argument("--base", required=True)
    c.add_argument("--head", required=True)
    c.add_argument("--repo")
    group = c.add_mutually_exclusive_group(required=True)
    group.add_argument("--manifest")
    group.add_argument("--find", action="store_true")
    c.add_argument("--runs", default=Path(os.getenv("LOCALAPPDATA", Path.home())) / "nc3-tstack" / "runs")
    args = parser.parse_args()
    if args.cmd == "take":
        print(take(args.src, args.dest, args.base, args.files)["manifest_sha256"])
    elif args.cmd == "verify":
        print(verify(args.dest, source=not args.snapshot_only, expected=args.expected)["manifest_sha256"])
    elif args.find:
        if not args.repo:
            parser.error("--find requires --repo")
        print(find(args.runs, args.repo, args.base, args.head))
    else:
        print(pr_check(args.manifest, args.repo, args.base, args.head))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f"ERROR: {error}")
