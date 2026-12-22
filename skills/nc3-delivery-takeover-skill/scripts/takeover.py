"""Single-writer succession records. Preserve original authors and all open review items."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nc3-delivery-leaving-pr-comments-skill/scripts"))
from outbound_check import require, git, digest


import re


def validate(source):
    require(isinstance(source["authors"], list) and source["author"] in source["authors"]
            and all(isinstance(a, str) and a.strip() and len(a.splitlines()) == 1 for a in source["authors"]),
            "Missing or invalid credit")
    require(isinstance(source["open_items"], list) and all(isinstance(i, str) and i.strip()
            for i in source["open_items"]), "Need stable open item IDs")


def replacement(source, slug):
    require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug), "Use a short neutral slug")
    require(source.get("refs_complete") is True and source.get("complete") is True
            and source.get("state") == "OPEN" and source.get("other_writer") is False,
            "Incomplete source or competing owner")
    validate(source)
    require(isinstance(source.get("branch"), str) and source["branch"].strip(), "Missing source branch")
    taken = {source["branch"]}
    for field in ("local_branches", "remote_branches", "open_pr_branches"):
        require(isinstance(source[field], list), "Missing branch inventory")
        taken.update(source[field])
    require(type(source["number"]) is int and source["number"] > 0
            and re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", source["head"]), "Bad source")
    base = f"takeover/{source['number']}-{slug}"
    candidate = base
    counter = 1
    while candidate in taken:
        counter += 1
        candidate = f"{base}-{counter}"
    return dict(branch=candidate, pin=source["head"], authors=source["authors"],
                open_items=source["open_items"], original_close=False, external_actions=[])


def claim(root, source, owner):
    validate(source)
    require(source["state"] == "OPEN" and owner.strip() and source["authors"], "Missing source or owner")
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", source["repo"]) and type(source["number"]) is int
            and source["number"] > 0 and re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", source["head"]), "Bad source")
    require(source.get("other_writer") is False, "Competing owner")
    require(isinstance(source["open_items"], list) and source["complete"] is True, "Read all feedback")
    key = digest(f"{source['repo'].casefold()}#{source['number']}".encode())
    root.mkdir(parents=True, exist_ok=True)
    path = root / (key + ".json")
    receipt = dict(owner=owner, source=source, credit=f"Continues #{source['number']} by {source['author']}",
                   authors=source["authors"], open_items=source["open_items"], original_close=False)
    with path.open("x", encoding="utf8") as f:
        json.dump(receipt, f, indent=2)
    return path


def recheck(saved, current, owner):
    require(owner == saved["owner"], "Different owner")
    old = saved["source"]
    validate(current)
    require(saved["authors"] == old["authors"] and saved["credit"] ==
            f"Continues #{old['number']} by {old['author']}", "Changed attribution")
    for field in ("base", "branch", "base_branch", "head_owner"):
        if field == "branch" and old.get(field) is None:
            continue  # An optional branch may first appear in the fresh replacement record.
        require(current.get(field) == old.get(field), "Source changed: " + field)
    for field in ("repo", "number", "head", "state", "author", "authors", "complete", "other_writer"):
        require(current[field] == old[field], "Source changed: " + field)
    return dict(credit=saved["credit"], authors=saved["authors"],
                open_items=list(dict.fromkeys(old["open_items"] + current["open_items"])),
                original_close=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["claim","recheck","credit","replacement"])
    p.add_argument("--slug")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--owner", required=True)
    args = p.parse_args()
    source = json.loads(args.source.read_bytes())
    if args.action == "claim":
        print(claim(args.run, source, args.owner))
    else:
        state = recheck(json.loads(args.run.read_bytes()), source, args.owner)
        if args.action == "replacement":
            require(args.slug, "Need --slug")
            state.update(replacement(dict(source, open_items=state["open_items"]), args.slug))
        print(json.dumps(state))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        sys.exit(f"Unable to complete the request: {error}")
