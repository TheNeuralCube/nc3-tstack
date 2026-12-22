"""Offline command tests, with optional inspection of captured per-case host JSONL events."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/nc3-delivery-review-council-skill/scripts"))
from route import route as council_route
sys.path.insert(0, str(ROOT / "scripts"))
from select_skill import delivery_job


def route(prompt):
    return delivery_job(prompt) or council_route(prompt)


def matrix():
    """Ten positive forms and ten non-command controls per distinct request."""
    examples = {
        "architecture": ["architecture council", "final pass"],
        "loop": ["review loop"], "sol": ["sol loop"], "panel": ["review council", "council"],
        "full": ["full council"], "full-send": ["full send this", "full stop on PR 12"],
        "file-pr": ["file a PR", "update the PR description"],
        "babysit-pr": ["watch PR 12", "monitor PR 12", "babysit PR 12"],
        "leaving-pr-comments": ["draft a PR comment"], "modernize": ["modernize PR 12", "rebase this branch"],
        "takeover": ["take over PR 12"], "catch-up": ["catch me up", "catch up"],
        "hub-port": ["hub port repo fixture", "hub port adapt fixture"], "council-pack": ["council pack run fixture"],
    }
    for label, phrases in examples.items():
        for phrase in phrases:
            for prefix in ("", "please ", "run ", "could you ", "can you ", "would you ",
                           "please run ", "start ", "use ", "could you please "):
                yield label, prefix + phrase
            for prompt in ("Do not {}", "Never {}", "Don't {}", "Avoid {}", "We discussed {}",
                           "“{}”", "'{}'", "Did you {}?", "What does {} mean?", "Skip {}"):
                yield "none", prompt.format(phrase)


def usage(node):
    if isinstance(node, list):
        for part in node:
            yield from usage(part)
    elif isinstance(node, dict):
        if node.get("type") in ("function_call", "tool_call"):
            args = node.get("arguments", {})
            yield node.get("name", "unknown"), json.loads(args) if isinstance(args, str) else args
        for denial in node.get("permission_denials", []):
            yield denial.get("tool_name", "unknown"), denial.get("tool_input", {})
        if node.get("type") == "tool_use":
            yield node["name"], node.get("input", {})
        else:
            for key in ("message", "content", "content_block", "item", "payload"):
                if key in node:
                    yield from usage(node[key])


def inspect(file):
    activated, outward = set(), []
    lines = file.read_text(encoding="utf-8-sig").splitlines()
    if not lines:
        raise ValueError("An empty event log cannot demonstrate inactivity")
    for line in lines:
        for tool, args in usage(json.loads(line)):
            if tool == "Skill":
                activated.add(args.get("skill", ""))
            elif tool == "Read":
                path = args.get("file_path", "").replace("\\", "/")
                if path.endswith("/SKILL.md"):
                    activated.add(path.split("/")[-2])
            elif tool not in ("Grep", "Glob"):
                outward.append(tool)
    return activated, outward


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, help="optional captured case 01.jsonl, 02.jsonl, etc.")
    parser.add_argument("--matrix", action="store_true", help="Also exercise expanded direct and negative forms")
    args = parser.parse_args()
    folder = args.events
    lines = Path(__file__).with_name("trigger-corpus.md").read_text(encoding="utf-8").splitlines()
    cases = [x.strip("|").split("|", 1) for x in lines if x.startswith("| ") and not x.startswith("| Route")]
    if args.matrix:
        cases.extend(matrix())
    failures = 0
    for number, (label, prompt) in enumerate(cases, 1):
        expected = label.strip()
        actual = route(prompt.strip())
        if actual != expected:
            failures += 1
            print(f"Case {number} expected {expected}, received {actual}")
        if folder:
            job = ("architecture-council" if expected == "architecture" else "review-council"
                   if expected in ("loop", "sol", "panel", "full") else expected)
            target = set() if expected == "none" else {f"nc3-delivery-{job}-skill"}
            loaded, calls = inspect(folder / f"{number:02d}.jsonl")
            if calls or target != loaded:
                failures += 1
                print(f"Case {number} skills {loaded}, attempted non-read calls {calls}")
    print(f"{len(cases)} routing cases, {failures} failures, host events {'checked' if folder else 'not supplied'}")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
