"""Assess a pinned change and rehearse its update in an isolated local clone."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-leaving-pr-comments-skill/scripts"))
from outbound_check import require, git, digest


import os
import subprocess


def close_plan(record, operator, kind="pr"):
    """Check a named close against fresh host evidence. No mutation or delegation."""
    import re
    target, current = record["target"], record["current"]
    require(record.get("direct") is True and record.get("cancelled") is False and operator.strip()
            and record.get("action") == "close-" + kind, "Explicit named action required")
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", target["repo"]) and type(target["number"]) is int
            and target["number"] > 0 and current["kind"] == kind and current["fresh"] is True
            and all(current[k] == target[k] for k in ("repo", "number", "id"))
            and isinstance(target["id"], str) and target["id"].strip(), "Wrong or stale target")
    if current["state"] == "CLOSED":
        return dict(state="ALREADY_CLOSED", external_actions=[])
    require(current["state"] == "OPEN" and current["author"] == operator
            and current.get("factory") is False, "Not an open operator-owned target")
    result = dict(state="REVIEW_CLOSE", target=target, external_actions=[])
    if kind == "pr":
        require(re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", target["head"])
                and current["head"] == target["head"] and current["queued"] is False
                and current["auto_merge"] is False, "PR changed or queued")
    elif kind == "issue":
        require(current["complete"] is True and isinstance(current["references"], list)
                and all(ref["state"] in ("CLOSED", "MERGED") for ref in current["references"]),
                "Unresolved or unknown issue references")
        result["reason"] = "NOT_PLANNED"
        if "by" in record:
            pr = record["by"]
            require(pr["fresh"] is True and pr["kind"] == "pr" and pr["state"] == "MERGED"
                    and pr["repo"] == target["repo"] and type(pr["number"]) is int and pr["number"] > 0,
                    "Completion requires a matching merged PR")
            result.update(reason="COMPLETED", by=pr["number"])
    else:
        raise ValueError("Unknown target kind")
    return result


def receipt(lane):
    require(Path(git(lane, "rev-parse", "--show-toplevel").strip()).resolve() == Path(lane).resolve(), "Use a repository root")
    def paths(*args):
        return git(lane, *args, "-z").split("\0")[:-1]
    git_dir = Path(git(lane, "rev-parse", "--absolute-git-dir").strip())
    active = [name for name in ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD",
                                "REVERT_HEAD", "BISECT_START", "sequencer", "index.lock")
              if (git_dir / name).exists()]
    return dict(head=git(lane, "rev-parse", "HEAD").strip(), active=active,
                tracked=paths("status", "--porcelain=v1", "-uno"),
                flagged=[s[2:] for s in paths("ls-files", "-v") if s.startswith("S ") or s[0].islower()],
                untracked=paths("ls-files", "--others", "--exclude-standard"),
                ignored=paths("ls-files", "--others", "--ignored", "--exclude-standard", "--directory"))


def facts(lane, base):
    require(isinstance(base, str) and base.strip(), "Need a base")
    source = receipt(lane)
    tip = source["head"]
    target = git(lane, "rev-parse", "--verify", "--end-of-options", base+"^{commit}").strip()
    fork = git(lane, "merge-base", target, tip).strip()
    def changed(end):
        return set(git(lane, "diff", "--no-renames", "--name-only", "-z", fork, end).split("\0")[:-1])
    delta = changed(tip)
    return dict(source=source, base=target, fork=fork, paths=sorted(delta), overlap=sorted(delta & changed(target)),
                current=target == fork, rollback=tip)


def rehearse(lane, base, out, mode, published):
    require(mode in ("merge","rebase"), "Unknown rehearsal")
    require(not published or mode == "merge", "Published branches require merge rehearsal")
    f = facts(lane, base)
    require(not any(f["source"][k] for k in ("flagged", "tracked", "untracked", "active")), "Dirty or hidden changes")
    require(not out.exists() and not out.resolve().is_relative_to(lane.resolve()), "Use new independent output")
    out.mkdir(parents=True)
    clone = out / "candidate"
    def run(*args):
        return subprocess.run(["git", "-c", "core.hooksPath="+os.devnull, "-c", "commit.gpgsign=false",
                               "-c", "user.name=Rehearsal", "-c", "user.email=test@example.invalid",
                               *args], capture_output=True, timeout=120, check=True)
    (out / "before.json").write_text(json.dumps(f, indent=2), encoding="utf8")
    try:
        # Fetch exactly the two commits, including detached or remote-tracking tips.
        fmt = git(lane, "rev-parse", "--show-object-format").strip()
        run("init", "--object-format=" + fmt, "--", str(clone))
        # Local protocol v0 can reject a pinned base after its branch advances.
        run("-C", str(clone), "-c", "protocol.version=2", "fetch", "--no-tags", "--no-recurse-submodules", "--",
            str(lane.resolve()), f["rollback"], f["base"])
        run("-C", str(clone), "checkout", "--detach", f["rollback"])
        run("-C", str(clone), mode, "--no-edit" if mode == "merge" else "--rebase-merges", f["base"])
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        f["state"] = "HOLD"
    else:
        f["candidate"] = receipt(clone)
        clean = not any(f["candidate"][key] for key in ("tracked", "untracked", "flagged", "active"))
        f["state"] = "REVIEW" if clean and f["source"] == receipt(lane) else "HOLD"
        f["comparison"] = git(clone, "diff", "--stat", f["base"], "HEAD")
    (out / "proof.json").write_text(json.dumps(f, indent=2), encoding="utf8")
    return f


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["facts","receipt","rebase","merge","close"])
    p.add_argument("--lane", type=Path)
    p.add_argument("--record", type=Path)
    p.add_argument("--operator")
    p.add_argument("--out", type=Path)
    p.add_argument("--base")
    p.add_argument("--unpublished", action="store_true")
    args = p.parse_args()
    if args.action == "close":
        require(args.record and args.operator, "Supply a named close record and verified operator")
        print(json.dumps(close_plan(json.loads(args.record.read_bytes()), args.operator)))
        sys.exit(0)
    require(args.lane, "Need --lane")
    if args.action == "receipt":
        result = receipt(args.lane)
    elif args.action == "facts":
        if not args.base:
            p.error("facts requires --base")
        result = facts(args.lane, args.base)
    else:
        require(args.out and args.base, "Need base and output")
        result = rehearse(args.lane, args.base, args.out, args.action, not args.unpublished)
    print(json.dumps(result))
    sys.exit(int(result.get("state") == "HOLD"))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        sys.exit(f"Unable to complete the request: {error}")
