"""Project-neutral question schema and the read-only side of the review receipt protocol."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys


def require(ok, why):
    if not ok:
        raise ValueError(why)


def load(path):
    return json.loads(path.read_bytes().decode("utf-8-sig"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_path(root, name):
    rel = PurePosixPath(name)
    require(rel.parts and not rel.is_absolute() and ".." not in rel.parts
            and "\\" not in name and ":" not in name, f"Unsafe arena path: {name}")
    current = root
    for part in rel.parts:
        current = current / part
        require(not current.is_symlink() and not (os.path.lexists(current) and
                getattr(current.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
                f"Links are not allowed in the arena: {name}")
    return current


def check_question(arena, cfg):
    q = cfg.get("question")
    require(isinstance(q, dict), "Set question in council-arena.json before starting a new run")
    if "seven_roster_sha256" in q:
        require(isinstance(q["seven_roster_sha256"], str)
                and re.fullmatch("[a-f0-9]{64}", q["seven_roster_sha256"]),
                "Set question.seven_roster_sha256 to the lowercase SHA-256 of the approved roster")
    axes = q.get("axes")
    require(isinstance(axes, list) and axes, "Declare at least one axis")
    ids = []
    for item in axes:
        require(isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip(),
                "Each axis needs an ID and a name")
        ident = str(item.get("id", ""))
        require(re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", ident), "Invalid axis ID")
        require(ident.lower() not in ids, f"Duplicate axis: {ident}")
        ids.append(ident.lower())
    for key in ("blind_headings", "final_headings"):
        labels = q.get(key)
        require(isinstance(labels, list) and labels and all(isinstance(s, str) and s.strip() for s in labels)
                and len(set(s.casefold().strip() for s in labels)) == len(labels),
                f"Provide unique heading strings in question.{key}")
    inputs = []
    for key in ("brief", "rubric"):
        name = q.get(key)
        require(isinstance(name, str) and name.lower().endswith(".md"), f"Set question.{key}")
        path = safe_path(arena, name)
        require(PurePosixPath(name).parts[0].lower() not in
                ("rounds", "sealed-baselines", "human-reports", "final-blueprint")
                and not path.name.lower().startswith("operator-decisions"), f"Reserved {key} path")
        require(path.is_file() and path.stat().st_size, f"Missing question {key}: {name}")
        inputs.append(path)
    require(inputs[0] != inputs[1], "Provide separate brief and rubric paths")
    if cfg.get("baseline_dir"):
        safe_path(arena, cfg["baseline_dir"])
        require(PurePosixPath(cfg["baseline_dir"]).parts[0] == "sealed-baselines",
                "Keep the baseline under sealed-baselines/")
    target = cfg.get("audit_target")
    if target is not None:
        require(isinstance(target, dict) and isinstance(target.get("live"), str) and target["live"],
                "Remove audit_target entirely or specify its live path")
        for key in ("live", "snapshot"):
            if target.get(key):
                path = Path(target[key])
                resolved = path.resolve()
                require(path.is_absolute() and not arena.is_relative_to(resolved)
                        and not resolved.is_relative_to(arena), "Keep audit paths absolute and outside the arena")
        for name in target.get("private_paths", []):
            rel = PurePosixPath(name.replace("\\", "/"))
            require(rel.parts and not rel.is_absolute() and ".." not in rel.parts and ":" not in name,
                    f"Invalid exclusion: {name}")
    return hashlib.sha256(json.dumps([q, cfg.get("audit_target"), cfg.get("baseline_dir"),
                                      cfg["word_caps"], cfg["min_post_seal_checks"], cfg["min_citation_urls"],
                                      cfg["parity_min"], *[sha(p) for p in inputs]],
                                     sort_keys=True).encode()).hexdigest()


def axes(cfg):
    return [str(item["id"]) for item in cfg["question"]["axes"]]


def verify_panel(folder, meta):
    panel = safe_path(folder, "panel")
    receipt = load(safe_path(panel, "receipt.json"))
    strict = meta.get("seven_roster_sha256")
    require(receipt["schema"] == ("review-council/2" if strict else "review-council/1")
            and receipt["architecture"] is True and receipt["tier"] == "full"
            and receipt["rounds"] in ((3, 4) if strict else (3,)), "A full review is required")
    require(receipt["verdict"] == "APPROVE" and receipt["arbiter"] == meta["model"],
            "An independent final ruling with no unresolved material findings is required")
    files = {}
    for path in panel.rglob("*"):
        name = path.relative_to(panel).as_posix()
        safe_path(panel, name)
        if name != "receipt.json" and path.is_file():
            files[name] = sha(path)
    require(receipt["files"] == files, "Panel files changed after the ruling")
    require({"plan.json", "seats.md", "report.md", "adjudication.json"} <= files.keys(),
            "Panel record is incomplete")
    plan = load(panel / "plan.json")
    require(plan["architecture"] is True and plan["tier"] == "full" and plan["arbiter"] == meta["model"],
            "Wrong panel for this arbiter")
    require({a["model"] for a in plan["authors"]} >= set(meta["author_models"]), "Missing design author")
    require(plan.get("seven_roster_sha256") == strict, "Wrong review roster pin")
    tasks = set()
    if strict:
        seats = list(plan["seats"].values())
        require(len({s["family"] for s in seats}) == 7 and {"astra", "fable"} <= {s["family"] for s in seats}
                and not {s["model"] for s in seats}.intersection([meta["model"], *meta["author_models"]])
                and plan["required"] == len(plan["seats"]) == 7 and
                all(not s["jester"] and not s["wrote_round"] and not s["same_as_arbiter"]
                    and s["senior"] == (s["family"] in ("astra", "fable"))
                    and s["weight"] == (1.5 if s["senior"] else 1) and s["maker"] != "xAI" for s in plan["seats"].values()),
                "Seven independent voting seats required")
    adjudication = load(panel / "adjudication.json")
    require(adjudication["verdict"] == "APPROVE", "Panel has no approval")
    senior_responses = adjudication.get("ruling", {}).get("senior_responses", {})
    if strict:
        # Load only the installed sibling driver. Never import from the reviewed arena.
        scripts = Path(__file__).resolve().parents[2] / "nc3-delivery-review-council-skill" / "scripts"
        require((scripts / "panel.py").is_file(), "Matching review skill required")
        sys.path.insert(0, str(scripts))
        try:
            import panel as driver
            require(Path(driver.__file__).resolve() == scripts / "panel.py", "Wrong review driver")
            driver.verify_ratification(panel, plan, receipt, adjudication)
        finally:
            sys.path.pop(0)
    for i in range(1, receipt["rounds"] + 1):
        prefix = f"round-{i}/"
        item = load(panel / prefix / "result.json")
        require(item["round"] == i and item["manifest_before"] == item["manifest_after"] and
                not item["stuck"] and set(item["ballots"]) == set(plan["seats"]), "Invalid round receipt")
        require(prefix + "questions.md" in files and prefix + "start.json" in files,
                "Panel inputs missing")
        start = load(panel / prefix / "start.json")
        expected = dict(meta["panel_inputs"])
        if strict and i >= 3:
            expected.update(driver.hashes(driver.blueprint(panel / prefix / "reviewed")))
        elif i == 3:
            draft = "final-blueprint/02-master-architecture-spec-v1-0.md"
            reviewed = safe_path(panel, prefix + "reviewed-draft.md")
            expected[draft] = sha(reviewed)
            require(safe_path(folder, PurePosixPath(draft).name).read_bytes() == reviewed.read_bytes(),
                    "Blueprint differs from the reviewed draft. No approval for new bytes")
        require(start["inputs"] == expected and start["manifest_sha256"] == item["manifest_before"],
                f"Round {i} omitted or changed required material")
        voters, makers = set(), set()
        for label, result in item["ballots"].items():
            require(result["counted"] == (result["identity"] != "DROPPED" and
                                           not plan["seats"][label]["jester"]), "Invalid vote weight")
            if result["identity"] == "DROPPED":
                continue
            seat = plan["seats"][label]
            require(result["identity"] in ("MATCH", "MATCH effort unverified") and
                    prefix + f"seat-{label}.md" in files and prefix + f"seat-{label}.json" in files,
                    f"Missing verified answer in round {i}")
            if strict:
                reply = result["attempts"][-1]
                require(result["identity"] == "MATCH" and reply["round_id"] == start["round_id"]
                        and reply["task_id"] not in tasks and reply["vote"].strip()
                        and reply["model"] == seat["model"] and reply["provider"] == seat["provider"]
                        and reply["effort"] == seat["effort"], "Invalid seven-seat response")
                tasks.add(reply["task_id"])
            if seat.get("senior"):
                require(bool(senior_responses.get(seat["family"], "").strip()), "Missing senior disposition")
            if seat["jester"]:
                require(result.get("weight") == 0, "The Jester never receives voting weight")
            else:
                voters.add(seat["model"])
                makers.add(seat["maker"])
        require(len(voters) == item["counted_voters"] and len(makers) == item["counted_makers"],
                "Invalid vote or maker count")
        require(len(voters) >= max(4, plan["required"]) and len(makers) >= 3, f"Round {i} has no quorum")
    return sha(panel / "receipt.json")
