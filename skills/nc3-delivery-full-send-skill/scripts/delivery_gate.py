"""Return one delivery step. A technical verdict never authorizes an external action."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-leaving-pr-comments-skill/scripts"))
from outbound_check import require, git, digest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-babysit-pr-skill/scripts"))
from pr_wait import readiness


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-review-council-skill/scripts"))
import snapshot
import panel


def reviewed(run, checkout, folder):
    if not checkout or not folder:
        return False
    receipt = snapshot.read(folder / "receipt.json")
    if (receipt["schema"] != "review-council/1" or receipt["verdict"] != "APPROVE"
            or receipt["tier"] != "loop" or receipt["architecture"] is not False):
        return False
    files = panel.inventory(folder)
    files.pop("receipt.json", None)
    if receipt["files"] != files:
        return False
    verdict = snapshot.read(folder / "review/verdict.json")
    pin = snapshot.pr_check(folder / "review/manifest.json", checkout, run["base"], run["head"])
    return (verdict["verdict"] == "APPROVE" and verdict["manifest_sha256"] == pin
            and run["review"].get("manifest_sha256") == pin
            and snapshot.read(folder / "adjudication.json")["verdict"] == "APPROVE")


def advance(run, checkout=None, folder=None):
    if run.get("cancelled") is not False:
        return "STOPPED"
    if run.get("direct") is not True or run.get("owner") is not True or run.get("delegated") is not False:
        return "BLOCKED"
    if run["command"] not in ("full send", "full stop"):
        return "BLOCKED"
    for step in ("proof", "review", "filing"):
        row = run.get(step)
        if not row:
            return "NEED_" + step.upper()
        if row.get("head") != run["head"] or row.get("base") != run["base"] or row.get("passed") is not True:
            return "BLOCKED"
        if step == "review" and not reviewed(run, checkout, folder):
            return "BLOCKED"
    if (run["filing"].get("repo"), run["filing"].get("number")) != (run["repo"], run["number"]):
        return "BLOCKED"
    if git(checkout, "rev-parse", "HEAD").strip() != run["head"]:
        return "BLOCKED"
    if run.get("worker"):
        return "FILED"
    if not run.get("reads"):
        return "NEED_READS"
    first, last = run["reads"]
    if (last["head"], last["base"], last["repo"], last["number"]) != (
            run["head"], run["base"], run["repo"], run["number"]):
        return "BLOCKED"
    return readiness(first, last, run.get("expect", []))[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--checkout", type=Path, help="Trusted local checkout")
    parser.add_argument("--run", type=Path, help="Completed independent review loop")
    args = parser.parse_args()
    try:
        state = advance(json.loads(args.record.read_bytes()), args.checkout, args.run)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        sys.exit("Invalid or stale delivery evidence")
    print(json.dumps(dict(state=state, merge=False, automatic=False)))
    sys.exit(0 if state == "READY" else 3 if state == "PENDING" else 1)
