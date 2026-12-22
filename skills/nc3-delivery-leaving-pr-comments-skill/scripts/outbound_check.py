"""Scan frozen text, inline review JSON and every new Git change. No network."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HARNESS = ("Codex", "Claude Code", "T3 Code", "Cursor")
SECRET = re.compile(r"gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[\w]{16,}|AKIA[A-Z0-9]{16}|"
                    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|sk-[\w-]{16,}|xox[baprs]-[\w-]{12,}|"
                    r"bearer\s+[\w.+/=-]{12,}|(?:key|token|secret|password)['\"]?\s*[:=]\s*['\"]?[\w.+/=-]{16,}", re.I)
LOCAL = re.compile(r"(?<![A-Za-z0-9])[a-z]:[\\/]|/(?:users|home)/|\\\\[^\\\s]+\\", re.I)
RUNNER = re.compile(r"/(?:home|Users)/runner/work/|D:[\\/]a[\\/]|C:[\\/]hostedtoolcache[\\/]", re.I)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def model_token_ok(token):
    return token in HARNESS or bool(re.fullmatch("[a-z0-9][a-z0-9.-]*", token)
        and token not in {"auto", "default"} and not re.search("-(low|medium|high|xhigh|max|ultra)$", token))


def git(repo, *args):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        env.pop(key, None)
    out = subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True, timeout=90)
    require(out.returncode == 0, "Git read failed: " + args[0])
    return out.stdout.decode("utf-8")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def body(raw):
    text = raw.decode("utf-8")
    require(not text.startswith("\ufeff") and "\0" not in text, "Need UTF-8 without BOM")
    return text


def private_terms(home, repo):
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", repo), "Specify owner/repo")
    rows = []
    control = Path(home) / ".nc3-tstack" / "private-terms.txt"
    for line in control.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, _, allowed = line.partition("  allow:")
        require(name.strip(), "Empty private term")
        if repo.casefold() not in allowed.casefold().split():
            rows.append(name.strip())
    return rows


def scan(text, terms, code=False):
    patterns = [("credential", SECRET)]
    if not code:
        patterns.append(("local-path", LOCAL))
    patterns.extend(("private-term", re.compile(re.escape(t), re.I)) for t in terms)
    for label, pattern in patterns:
        for match in pattern.finditer(text):
            if label == "local-path" and RUNNER.match(text, match.start()):
                continue
            yield {"rule": label, "byte": len(text[:match.start()].encode())}


def values(obj, field="$"):
    if isinstance(obj, str):
        yield field, obj
    elif isinstance(obj, dict):
        for key, value in obj.items():
            yield field + ".<key>", key
            safe_key = key if key in ("body", "comments", "extra", "path", "line", "side") else "<value>"
            yield from values(value, field + "." + safe_key)
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            yield from values(value, f"{field}[{i}]")


def check(raw, terms, as_json=False, login=None):
    text = body(raw)
    def unique(items):
        require(len(dict(items)) == len(items), "Duplicate JSON fields")
        return dict(items)
    data = json.loads(text, object_pairs_hook=unique) if as_json else text
    hits = [dict(hit, field=k) for k, value in values(data) for hit in scan(value, terms)]
    if login is not None:
        bodies = [text]
        if as_json:
            require(isinstance(data, dict), "Expected a review object")
            bodies = [i["body"] for i in data.get("comments", [])]
            if data.get("body"):
                bodies.append(data["body"])
            require(bodies, "No comment bodies")
        for i, message in enumerate(bodies):
            m = re.match(r"^> \[!NOTE\]\r?\n> 🤖 \*\*(.+?) responding on behalf of ([\w-]+)\*\*(?:\r?\n|$)", message)
            if not m or not model_token_ok(m[1]) or m[2] != login or not message[m.end():].strip():
                hits.append(dict(rule="attribution", field=f"body[{i}]", byte=0))
    return hits


def review_diff(repo, base, head):
    return git(repo, "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-textconv",
               "--src-prefix=a/", "--dst-prefix=b/", base + "..." + head)


def anchor(diff, path, line, side):
    require(side in ("LEFT", "RIGHT") and type(line) is int and line > 0, "Bad anchor")
    active = False
    old = new = left = None
    for row in diff.splitlines():
        if row.startswith("diff --git "):
            active, old, left = False, None, None
        elif old is None and row.startswith("--- "):
            left = row[4:].removesuffix("\t").removeprefix("a/")
        elif old is None and row.startswith("+++ "):
            active = (left if side == "LEFT" else row[4:].removesuffix("\t").removeprefix("b/")) == path
        elif active and row.startswith("@@ "):
            m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", row)
            old, new = int(m[1]), int(m[2])
        elif active and old is not None and row[:1] in ("+", "-", " "):
            if (side == "LEFT" and row[0] != "+" and line == old or
                    side == "RIGHT" and row[0] != "-" and line == new):
                return True
            old += row[0] != "+"
            new += row[0] != "-"
    return False


def scan_push(repo, tip, exclusions, terms):
    require(tip, "A new tip is required")
    for sha in [tip, *exclusions]:
        require(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", sha), "Need exact commit IDs")
        require(git(repo, "cat-file", "-t", sha).strip() == "commit", "Expected a commit")
    require(exclusions, "Explicit comparison base required")
    commits = git(repo, "rev-list", tip, "--not", *exclusions).splitlines()
    for sha in commits:
        message = git(repo, "show", "-s", "--format=%B", sha)
        data = git(repo, "show", "-m", "--root", "--no-ext-diff", "--no-textconv", "--format=",
                   "--unified=0", "--no-renames", sha)
        require(not re.search(r"(?m)^Binary files ", data), "Binary change needs manual review")
        additions = "\n".join(r[1:] for r in data.splitlines() if r.startswith("+"))
        if list(scan(message + "\n" + additions, terms, code=True)):
            raise ValueError("Outbound hit in " + sha)
    return commits


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", required=True)
    p.add_argument("--home", type=Path, default=Path.home())
    p.add_argument("--comment", action="store_true")
    p.add_argument("--code", action="store_true")
    p.add_argument("--new")
    p.add_argument("--not", dest="exclude", action="append", default=[])
    p.add_argument("--base")
    p.add_argument("--head")
    p.add_argument("files", nargs="*", type=Path)
    args = p.parse_args()
    terms = private_terms(args.home, args.repo)
    print("private terms loaded:", len(terms))
    if args.code:
        require(args.new and not args.files and not args.comment, "Choose code or files")
        print("Checked commits:", len(scan_push(".", args.new, args.exclude, terms)))
        return 0
    require(args.files, "No files to scan")
    login = None
    if args.comment:
        index = args.home / ".nc3-tstack/operator.json"
        if not index.is_file():
            print("held: no operator login")
            return 1
        login = json.loads(index.read_text(encoding="utf-8-sig"))["login"]
        require(re.fullmatch(r"[\w-]+", login), "Invalid operator")
    failed = False
    for f in args.files:
        raw = f.read_bytes()
        is_json = f.suffix.lower() == ".json"
        hits = check(raw, terms, is_json, login)
        if args.comment and is_json:
            review = json.loads(raw)
            if review.get("comments"):
                require(args.base and args.head and review.get("commit_id") == args.head, "Stale review")
                require(all(re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", x) for x in (args.base, args.head)), "Pin commits")
                diff = review_diff(".", args.base, args.head)
                for item in review["comments"]:
                    require(anchor(diff, item["path"], item["line"], item["side"]), "Invalid inline target")
        print(json.dumps(dict(file=f.name, sha256=digest(raw), hits=hits)))
        failed |= bool(hits)
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print("HOLD", type(exc).__name__)
        sys.exit(2)
