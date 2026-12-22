"""Evaluate two observed PR snapshots. The owning host subscribes to events."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-leaving-pr-comments-skill/scripts"))
from outbound_check import require, git, digest


import re
import math


def key(row):
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", row["repo"]) and type(row["number"]) is int
            and row["number"] > 0, "Invalid PR")
    for field in ("head", "base"):
        require(re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", row[field]), "Invalid SHA")
    return (row["repo"], row["number"], row["head"], row["base"])


def readiness(first, last, expect=(), merge_only=False):
    if key(first) != key(last):
        return "PENDING", ["head or base moved"]
    pending, blocked = set(), set()
    if not merge_only:
        require(all(type(x["observed"]) in (float, int) and math.isfinite(x["observed"])
                    and x["observed"] >= 0 for x in (first, last)), "Invalid observation time")
    for row in (first, last):
        if row["state"] != "OPEN" or row["auto_merge"] is not False or row["queued"] is not False:
            blocked.add("closed, automatic merge, queue or missing permission state")
        if merge_only:
            continue
        if (row["draft"] is not False or type(row["unresolved"]) is not int
                or row["unresolved"] != 0 or row["changes_requested"] is not False):
            blocked.add("draft or review objection")
        if row["merge_state"] not in ("CLEAN", "HAS_HOOKS") or row["base_drift"] is not False:
            blocked.add("base drift or merge state")
        checks = row["checks"]
        required = row["required"]
        require(isinstance(required, list) and isinstance(checks, dict), "Unknown check policy")
        policy = row.get("policy", "named" if required else "unknown")
        if policy not in ("named", "none", "no-plan") or (policy == "named" and not required):
            blocked.add("unknown protection policy")
        names = set(required or checks) | set(expect)
        names.update(k for k, v in checks.items() if v.get("isRequired") is True)
        bindings = row.get("bindings", {})
        names.update(bindings)
        if not required:
            workflows = row.get("workflows")
            if not isinstance(workflows, list):
                blocked.add("expected workflow inventory unavailable")
            else:
                for workflow in workflows:
                    if workflow in checks:
                        names.add(workflow)
                    elif row.get("minutes_since_push") is None or row["minutes_since_push"] < 10:
                        pending.add("waiting for workflow " + workflow)
        if row.get("review_requests"):
            pending.add("requested review outstanding")
        for name in names:
            item = checks.get(name)
            if not item or item.get("head") != row["head"]:
                elapsed = row.get("minutes_since_push")
                (blocked if elapsed is not None and elapsed >= 30 else pending).add("missing " + name)
            elif name in bindings and (not bindings[name] or any(
                    k not in ("app_id", "workflow_repo", "workflow_path") or not v or item.get(k) != v
                    for k, v in bindings[name].items())):
                blocked.add("wrong check source " + name)
            elif item["state"] in ("PENDING", "IN_PROGRESS", "QUEUED"):
                pending.add("running " + name)
            elif item["state"] != "SUCCESS":
                blocked.add("failed or unknown " + name)
    if blocked:
        return "BLOCKED", sorted(blocked | pending)
    if not merge_only and (last["observed"] - first["observed"] < 10 or
                           any(first.get(k) != last.get(k) for k in (
                               "checks", "required", "policy", "bindings", "workflows", "merge_state",
                               "review_requests", "review_digest"))):
        pending.add("wait for two matching reads ten seconds apart")
    return ("PENDING", sorted(pending)) if pending else ("CLEAR" if merge_only else "READY", [])


def deadline(row, reasons):
    ages = [30 if r.startswith("missing ") else 10 for r in reasons
            if r.startswith(("missing ", "waiting for workflow "))]
    elapsed = row.get("minutes_since_push")
    deadlines = [row["observed"] + (a - elapsed) * 60 for a in ages
                 if elapsed is not None and a > elapsed]
    if any("matching reads" in r or "head or base moved" in r for r in reasons):
        deadlines.append(row["observed"] + 10)
    return min(deadlines, default=None)


def event(first, last, owner, mode, history, expect=()):
    state, reasons = readiness(first, last, expect)
    identity = list(key(last))
    if history:
        require(history["owner"] == owner and history["pr"] == identity[:2], "Different watcher")
    seen = history.get("seen", []) if history else []
    incident = digest(json.dumps([identity, state, reasons], sort_keys=True).encode())
    action = "REPORT"
    if (mode == "babysit" and state == "BLOCKED" and incident not in seen
            and all(r["state"] == "OPEN" and r["auto_merge"] is False and r["queued"] is False
                    for r in (first, last))):
        action = "INSPECT_ONCE"
        seen = [*seen, incident]
    return dict(owner=owner, pr=identity[:2], seen=seen, state=state, reasons=reasons, action=action,
                head=last["head"], base=last["base"], next_read=deadline(last, reasons))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reads", type=Path)
    p.add_argument("--once", action="store_true")
    p.add_argument("--merge-state", action="store_true")
    p.add_argument("--expect", action="append", default=[])
    p.add_argument("--mode", choices=["watch","monitor","babysit"], default="watch")
    p.add_argument("--owner")
    p.add_argument("--previous", type=Path)
    args = p.parse_args()
    try:
        first, last = json.loads(args.reads.read_bytes())
        if args.once or args.merge_state:
            state, reasons = readiness(first, last, args.expect, args.merge_state)
            result = dict(state=state, reasons=reasons, next_read=None if args.merge_state else deadline(last, reasons))
        else:
            require(args.owner, "Identify the owner")
            prior = json.loads(args.previous.read_bytes()) if args.previous else {}
            result = event(first,last,args.owner,args.mode,prior,args.expect)
        print(json.dumps(result))
        sys.exit({"READY":0, "CLEAR":0, "BLOCKED":1, "PENDING":3}[result["state"]])
    except (ValueError, OSError, TypeError, KeyError) as error:
        sys.exit(2)
