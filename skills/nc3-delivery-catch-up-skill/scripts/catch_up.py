"""Reconstruct state from a named evidence record with no remote side effects."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-leaving-pr-comments-skill/scripts"))
from outbound_check import require, git, digest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-modernize-skill/scripts"))
from modernize import close_plan, receipt


def assess(record, lane=None):
    state = record.get("state", "UNKNOWN")
    result = dict(state=state, action="HOLD", settle_eligible=False, remote_actions=[])
    if record.get("fresh") is not True or not record.get("evidence"):
        return result
    if state == "OPEN":
        result["action"] = "REVIEW" if record.get("needed") is True else "REASSESS"
        if record.get("continued") is True and record.get("owned") is True:
            result["action"] = "CONTINUE_LOCAL" if record.get("needed") is True else "REASSESS"
    if state not in ("MERGED", "CLOSED"):
        return result
    result["action"] = "DONE" if record.get("completed") is True else "VERIFY_OUTCOMES"
    if record.get("needed") is True and state == "CLOSED":
        result["action"] = "REASSESS"
        return result
    linked = record.get("linked")
    if (record.get("drop_requested") is True and record.get("t3") is True
            and record.get("completed") is True and record.get("owned") is True
            and record.get("all_pages") is True and isinstance(linked, list) and linked
            and all(item in ("MERGED", "CLOSED") for item in linked)):
        if lane:
            status = receipt(lane)
            result["settle_eligible"] = (status["head"] == record.get("lane_head") and
                                         not any(status[k] for k in ("tracked","flagged","untracked","ignored","active")))
        else:
            result["settle_eligible"] = record.get("has_lane") is False
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("record", type=Path)
    p.add_argument("--lane", type=Path)
    p.add_argument("--close-issue", metavar="VERIFIED_OPERATOR", help="Preview only a separately named issue")
    args = p.parse_args()
    record = json.loads(args.record.read_bytes())
    result = close_plan(record, args.close_issue, "issue") if args.close_issue else assess(record, args.lane)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        sys.exit(f"Unable to complete the request: {error}")
