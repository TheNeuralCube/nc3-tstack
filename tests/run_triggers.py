"""Offline command tests, with optional inspection of captured per-case host JSONL events."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/nc3-delivery-review-council-skill/scripts"))
from route import route


def usage(node):
    if isinstance(node, list):
        for part in node:
            yield from usage(part)
    elif isinstance(node, dict):
        if node.get("type") == "tool_use":
            yield node["name"], node.get("input", {})
        else:
            for key in ("message", "content", "content_block"):
                if key in node:
                    yield from usage(node[key])


def inspect(file):
    activated, outward = set(), []
    for line in file.read_text(encoding="utf-8-sig").splitlines():
        for tool, args in usage(json.loads(line)):
            if tool == "Skill":
                activated.add(args.get("skill", ""))
            elif tool == "Read":
                path = args.get("file_path", "").replace("\\", "/")
                if path.endswith("/SKILL.md"):
                    activated.add(path.split("/")[-2])
            elif tool not in ("Grep", "Glob", "AskUserQuestion"):
                outward.append(tool)
    return activated, outward


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, help="optional captured case 01.jsonl, 02.jsonl, etc.")
    folder = parser.parse_args().events
    lines = Path(__file__).with_name("trigger-corpus.md").read_text(encoding="utf-8").splitlines()
    cases = [x.strip("|").split("|", 1) for x in lines if x.startswith("| ") and not x.startswith("| Route")]
    failures = 0
    for number, (label, prompt) in enumerate(cases, 1):
        expected = label.strip()
        actual = route(prompt.strip())
        if actual != expected:
            failures += 1
            print(f"Case {number} expected {expected}, received {actual}")
        if folder:
            chosen = "architecture" if expected == "architecture" else "review"
            target = set() if expected == "none" else {f"nc3-delivery-{chosen}-council-skill"}
            loaded, calls = inspect(folder / f"{number:02d}.jsonl")
            if calls or target != loaded:
                failures += 1
                print(f"Case {number} skills {loaded}, attempted non-read calls {calls}")
    print(f"{len(cases)} routing cases, {failures} failures, host events {'checked' if folder else 'not supplied'}")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
