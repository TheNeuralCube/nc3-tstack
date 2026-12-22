"""Bind a filing proposal to verified content, provenance and the intended target."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-leaving-pr-comments-skill/scripts"))
from outbound_check import require, git, digest


import re
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-review-council-skill/scripts"))
from outbound_check import check, body, model_token_ok, HARNESS, private_terms, scan_push


CLOSURE = re.compile(
    r"\b(fix(?:es|ed)?|clos(?:e|es|ed)|resolv(?:e|es|ed))(?::\s*|\s+)"
    r"([A-Z]+-\d+|(?:[\w.-]+/[\w.-]+)?#\d+)", re.I)


def validate(title, description, terms, closes=None):
    require(title.strip() and len(title.strip().splitlines()) == 1 and description.strip(), "Missing title or body")
    require(not check(title, terms) and not check(description, terms), "Outbound scan failed")
    text = body(description).strip()
    require(re.search(r"(?m)^## Verification\s*\n\S", text), "Missing verification")
    lines = text.splitlines()
    attribution = re.fullmatch(r"Created with (.+)\.", lines[-1])
    require(attribution, "Missing final attribution")
    models, sep, harness = attribution[1].rpartition(" in ")
    require(harness in HARNESS and (not sep or all(map(model_token_ok, models.split(", ")))), "Unknown attribution")
    for line in lines[:-1]:
        require(not re.search(r"Created with |Co-Authored-By:|Generated (?:by|with) (?:Codex|Claude|Cursor|T3)", line, re.I),
                "Duplicate attribution")
    for match in CLOSURE.finditer(body(title)+"\n"+text):
        require(match[1] == "Fixes" and match[2] == closes, "Unapproved closure")
    return dict(title=digest(title), body=digest(description))


OPEN = "<!-- review-council -->"
CLOSE = "<!-- /review-council -->"


def splice(original, block, terms):
    """Replace only the review section. Preserve all other bytes including CRLF."""
    text, section = body(original), body(block).strip()
    require(section and not check(block, terms) and not any(m in section for m in (OPEN, CLOSE)),
            "Invalid review block")
    require(not CLOSURE.search(section) and not re.search(r"(?m)^\s*(?:~~~|\x60{3})", section),
            "Review block cannot change issue state or open a fence")
    markers = []
    fence = model = None
    offset = 0
    for line in text.splitlines(keepends=True):
        match = re.match(r"^ {0,3}(\x60{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token.startswith(fence) and not line[match.end():].strip():
                fence = None
        if OPEN in line or CLOSE in line:
            require(not fence and line.rstrip("\r\n") in (OPEN, CLOSE), "Ambiguous council marker")
            markers.append((offset, line.rstrip("\r\n")))
        if not fence and line.startswith("Created with ") and not text[offset+len(line):].strip():
            model = offset
        offset += len(line)
    require(not fence and [m for _, m in markers] in ([], [OPEN, CLOSE]), "Invalid marker pair")
    nl = "\r\n" if "\r\n" in text else "\n"
    updated = nl.join([OPEN, *section.splitlines(), CLOSE])
    if markers:
        start, end = markers[0][0], markers[1][0] + len(CLOSE)
        return (text[:start] + updated + text[end:]).encode()
    pos = model if model is not None else len(text)
    sep = nl if pos and not text[:pos].endswith("\n") else ""
    return (text[:pos] + sep + updated + nl + text[pos:]).encode()


def update(repo, request, manifest, original, block, terms, output):
    from snapshot import pr_check
    require(request["body_sha256"] == digest(original), "Description changed")
    require(all(re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", request[k]) for k in ("head", "base")),
            "Pin head and base")
    pin = pr_check(manifest, repo, request["base"], request["head"])
    content = (f"Snapshot matched {request['head']} against {request['base']} ({pin})\n\n".encode() + block)
    result = splice(original, content, terms)
    if result == original:
        return dict(action="UNCHANGED")
    require(not output.resolve().is_relative_to(repo.resolve()), "Use a separate recovery directory")
    output.mkdir(parents=True, exist_ok=False)
    (output / "original.md").write_bytes(original)
    (output / "proposal.md").write_bytes(result)
    return dict(action="REVIEW_UPDATE", original=digest(original), proposal=digest(result), manifest=pin)


def prepare(repo, request, terms):
    require(request.get("head_owner", request["repo"].split("/")[0]) == request["repo"].split("/")[0],
            "Fork requests require separate review")
    branch = git(repo, "symbolic-ref", "--short", "HEAD").strip()
    head = git(repo, "rev-parse", "HEAD").strip()
    require(branch == request["branch"] != request["base_branch"] and head == request["head"], "Branch moved")
    require(not any(s[0].islower() or s.startswith("S ") for s in git(repo,"ls-files","-v","-z").split("\0") if s),
            "Review hidden index flags first")
    require(not git(repo, "status", "--porcelain=v1", "-uall"), "Commit intended scope separately first")
    base = request["base"]
    require(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", base), "Base required")
    require(git(repo, "rev-parse", "--verify", "refs/heads/"+request["base_branch"]).strip() == base,
            "Base changed")
    remote = git(repo, "config", "--get", "remote.origin.url").strip()
    require(git(repo, "remote", "get-url", "--push", "--all", "origin").strip() == remote,
            "Push destination is redirected or ambiguous")
    require(remote in {scheme + request["repo"] + suffix for scheme in
                       ("https://github.com/", "git@github.com:") for suffix in ("", ".git")}, "Wrong destination")
    changes = git(repo, "diff", "--no-renames", "--name-only", "-z", base+"..."+head).split("\0")[:-1]
    require(changes and sorted(changes) == sorted(request["paths"]), "Scope differs from approved paths")
    commits = scan_push(repo, head, [base], terms)
    require(commits, "No commits")
    matches = [pr for pr in request["open_prs"] if pr["repo"] == request["repo"] and
               pr["head_owner"] == request["repo"].split("/")[0] and pr["branch"] == branch]
    require(len(matches) <= 1 and (not matches or matches[0]["base_branch"] == request["base_branch"]),
            "Resolve conflicting PRs")
    return dict(branch=branch, head=head, base=base, paths=changes, commits=commits,
                existing=matches[0]["number"] if matches else None, action="REVIEW_EXISTING" if matches else "DRAFT")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["check", "prepare", "update"])
    p.add_argument("--title", type=Path)
    p.add_argument("--block", type=Path)
    p.add_argument("--manifest", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--body", type=Path, required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--home", type=Path, default=Path.home())
    p.add_argument("--closes")
    p.add_argument("--request", type=Path)
    p.add_argument("--checkout", type=Path)
    args = p.parse_args()
    terms = private_terms(args.home, args.repo)
    if args.action == "update":
        require(args.request and args.checkout and args.manifest and args.block and args.out,
                "Need request, checkout, manifest, block and new output")
        request = json.loads(args.request.read_bytes())
        require(request["repo"] == args.repo, "Wrong repository")
        print(json.dumps(update(args.checkout, request, args.manifest, args.body.read_bytes(),
                                args.block.read_bytes(), terms, args.out)))
        sys.exit(0)
    require(args.title, "Title required")
    result = validate(args.title.read_bytes(), args.body.read_bytes(), terms, args.closes)
    if args.action == "prepare":
        require(args.checkout and args.request, "Need checkout and request")
        request = json.loads(args.request.read_bytes())
        require(request["repo"] == args.repo, "Wrong repository")
        result.update(prepare(args.checkout, request, terms))
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        sys.exit(f"Unable to complete the request: {error}")
