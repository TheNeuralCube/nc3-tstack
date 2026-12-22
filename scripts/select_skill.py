"""Offline routing hints for direct requests. No authority to execute."""
import re
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/nc3-delivery-review-council-skill/scripts"))
from route import route

JOBS = {
    "council-pack": r"council pack",
    "leaving-pr-comments": r"(?:leave|draft|check|post) (?:an? )?(?:inline )?pr comment",
    "babysit-pr": r"(?:watch|monitor|babysit) (?:this |the )?(?:pr|pull request)",
    "file-pr": r"(?:file|open|prepare) (?:a |the )?(?:pr|pull request)|update (?:the )?pr description",
    "modernize": r"(?:modernize|rebase) (?:this |the )?(?:branch|pr|pull request)",
    "full-send": r"full (?:send|stop) (?:this|on|the|pr|my)",
    "takeover": r"take over (?:the |this )?(?:pr|pull request|branch|thread)",
    "catch-up": r"catch (?:me )?up",
    "hub-port": r"hub port",
}


def delivery_job(text):
    value = text.strip().casefold().replace("’", "'")
    value = re.sub(r'“[^”]*”|"[^"]*"|`[^`]*`|(?<!\w)\'[^\']*\'(?!\w)', "", value).strip()
    if re.search(r"\b(?:no|not|skip|hold|stop now|never|avoid|don't|cancel|without)\b", value):
        return None
    value = re.sub(r"^(?:please |can you |could you |would you |run |start |use )+", "", value)
    if re.search(r"\b(?:means?|quoted|definition)\b", value) or re.match(
            r"^council pack (?:status|results|history)\b", value):
        return None
    for name, pattern in JOBS.items():
        if re.match(rf"^(?:[/$]nc3-delivery-{name}-skill|{pattern})\b", value):
            return name
    return None


if __name__ == "__main__":
    text = " ".join(sys.argv[1:])
    print(json.dumps(dict(selection=delivery_job(text) or route(text), external_authority=False)))
