"""Local review records. Never calls an agent, posts a review, or changes source files."""
import argparse
import json
from pathlib import Path
import sys
import uuid

import seat_check
from snapshot import checked_manifest, digest, fingerprint, inside, read, save, verify, walk


def require(rule, message):
    if not rule:
        raise ValueError(message)


def content(path):
    return digest(path.read_bytes())


def inventory(folder):
    return {name: content(folder / name) for name in sorted(walk(folder))}


def initialize(run, capabilities, **kw):
    plan = seat_check.plan(capabilities, **kw)
    if plan["architecture"] and (run.parent / "final-meta.json").is_file():
        check_profile(plan, read(run.parent / "final-meta.json"))
    run.mkdir(parents=True, exist_ok=False)
    save(run / "plan.json", plan)
    table = ["# Council seats", "", "| Seat | Model | Maker | Role | Effort |",
             "|---|---|---|---|---|"]
    for letter, seat in plan["seats"].items():
        role = ("Jester (weight 0)" if seat["jester"] else
                "senior (1.5 only on joint choice)" if seat["senior"] else "reviewer (weight 1)")
        table.append(f"| {letter} | {seat['model']} | {seat['maker']} | {role} | {seat['effort']} |")
    table += ["", "## Gaps", ""] + [f"- {d['model']} — {d['reason']}" for d in plan["dropped"]]
    table.extend(plan["warnings"])
    (run / "seats.md").write_text("\n".join(table) + "\n", encoding="utf-8")
    return plan


def check_profile(plan, meta):
    require(meta.get("seven_roster_sha256") == plan.get("seven_roster_sha256"),
            "Review roster differs from the arena policy")


BLUEPRINT = ("01-master-forensic-synthesis.md", "02-master-architecture-spec-v1-0.md",
             "03-council-adjudication-log.md")
SUMMARY = "04-summary.html"


def strict_final(plan):
    return plan["architecture"] and bool(plan.get("seven_roster_sha256"))


def blueprint(folder):
    names = list(BLUEPRINT)
    if (folder / SUMMARY).exists():
        names.append(SUMMARY)
    data = {name: inside(folder, name).read_bytes() for name in names}
    require(all(body.strip() for body in data.values()), "Empty blueprint document")
    return data


def hashes(data):
    return {"final-blueprint/" + name: digest(body) for name, body in data.items()}


def history(run, plan, *, closed=False):
    require(closed or not (run / "receipt.json").exists(), "The run is closed")
    if strict_final(plan):
        require(plan["budget"] in (3, 4), "Invalid ratification budget")
        require(plan["tier"] == "full" and plan["required"] == len(plan["seats"]) == 7,
                "All seven original seats are required")
        require(all(path.name in {f"round-{i}" for i in range(1, plan["budget"] + 1)}
                    for path in run.glob("round-*")), "Unexpected round outside the authorized budget")
    results = []
    for index in range(1, plan["budget"] + 1):
        folder = run / f"round-{index}"
        path = folder / "result.json"
        if not path.exists():
            break
        result = read(path)
        seal = result.pop("result_sha256")
        require(seal == fingerprint(result), f"Round {index} result changed")
        result["result_sha256"] = seal
        members = inventory(folder)
        members.pop("result.json")
        require(result["files"] == members, f"Round {index} files changed")
        require(result["plan"] == fingerprint(plan), "Roster changed")
        require(result["previous"] == fingerprint(results), "Prior round changed")
        results.append(result)
    return results


def prepare(run, snapshot, questions):
    plan = read(run / "plan.json")
    prior = history(run, plan)
    n = len(prior) + 1
    require(n <= plan["budget"], "Round budget reached")
    if n > 3 and not strict_final(plan):
        require(any(v["severity"] in ("blocker", "should") and v["status"] == "open"
                    for v in prior[-1]["ledger"].values()), "No open material finding for extra rounds")
    require(not prior or not prior[-1]["stuck"], "Review stopped. Resolve the gap with the operator")
    require(questions.is_file() and questions.read_text(encoding="utf-8-sig").strip(), "Empty questions")
    snapshot = snapshot.resolve(strict=True)
    manifest = verify(snapshot)
    inputs = {name: file["sha256"] for name, file in manifest["files"].items()}
    draft = None
    frozen = None
    if plan.get("seven_roster_sha256") and not plan["architecture"]:
        if n == 2:
            require(manifest["manifest_sha256"] == prior[0]["manifest_before"],
                    "Cross-examination requires the original snapshot")
        if n == 3:
            name = "review-draft.md"
            original = read(run / "round-1" / "manifest.json")
            require(name not in original["files"] and name in inputs
                    and all(manifest[k] == original[k] for k in ("source", "base", "head"))
                    and {k: v for k, v in manifest["files"].items() if k != name} == original["files"],
                    "Round 3 requires the original material plus review-draft.md")
            draft = (snapshot / "tree" / name).read_bytes()
            require(draft.strip(), "Draft is empty")
    if plan["architecture"]:
        require(not manifest["git"] and bool(manifest["selected"]), "Select the allowed arena files")
        require(Path(manifest["source"]) == run.parent.parent, "Wrong arena material")
        require(not any(p.startswith("final-blueprint/panel/") for p in manifest["selected"]),
                "Seat answers must stay out of the architecture input")
        meta = read(run.parent / "final-meta.json")
        check_profile(plan, meta)
        require(run.name == "panel" and plan["arbiter"] == meta["model"] and
                set(meta["author_models"]) <= {a["model"] for a in plan["authors"]},
                "Wrong arbiter, location or incomplete design author list")
        expected = dict(meta["panel_inputs"])
        if n >= 3 and strict_final(plan):
            frozen = blueprint(run.parent)
            expected.update(hashes(frozen))
            if n == 4:
                require(not (run / "decision-request.json").exists(), "Resolve the pending decision first")
                require(frozen != blueprint(run / "round-3" / "reviewed"),
                        "A return requires a changed blueprint. Do not reroll a vote")
        elif n == 3:
            name = "final-blueprint/02-master-architecture-spec-v1-0.md"
            require(name in inputs, "Round 3 requires the arbiter's draft")
            draft = (snapshot / "tree" / name).read_bytes()
            require(draft.strip(), "Draft is empty")
            expected[name] = digest(draft)
        require(inputs == expected, "Pin exactly the required designs, brief, rubric and operator decisions")
    folder = run / f"round-{n}"
    folder.mkdir()
    (folder / "questions.md").write_bytes(questions.read_bytes())
    if frozen:
        (folder / "reviewed").mkdir()
        for name, data in frozen.items():
            (folder / "reviewed" / name).write_bytes(data)
    if draft is not None:
        (folder / "reviewed-draft.md").write_bytes(draft)
    save(folder / "manifest.json", manifest)
    save(folder / "start.json", dict(round=n, round_id=uuid.uuid4().hex, plan=fingerprint(plan), previous=fingerprint(prior),
         snapshot=str(snapshot), manifest_sha256=manifest["manifest_sha256"], inputs=inputs,
         questions=content(folder / "questions.md")))
    return folder


def identity(seat, attempts, manifest):
    require(isinstance(attempts, list) and 1 <= len(attempts) <= 2, "One attempt and one retry at most")
    for i, reply in enumerate(attempts):
        match = seat_check.check(seat["model"], seat["effort"], reply.get("model"), reply.get("effort"))
        if reply.get("provider", seat["provider"]) != seat["provider"]:
            match = "MISMATCH"
        if reply.get("status") == "ok" and match != "MISMATCH":
            require(i + 1 == len(attempts), "Do not reroll a successful response")
            require(reply.get("manifest_sha256") == manifest, "Answer is for different material")
            return match
    require(len(attempts) == 2, "Retry the same seat once before dropping it")
    return "DROPPED"


def seal_round(run):
    plan = read(run / "plan.json")
    prior = history(run, plan)
    n = len(prior) + 1
    require(n <= plan["budget"], "Budget exhausted")
    result = collect(run, plan, prior)
    save(run / f"round-{n}" / "result.json", result)
    return result


def collect(run, plan, prior, *, replay=False):
    n = len(prior) + 1
    folder = run / f"round-{n}"
    start = read(folder / "start.json")
    require(start["round"] == n and start["plan"] == fingerprint(plan) and
            start["previous"] == fingerprint(prior), "Run changed since preparation")
    require(content(folder / "questions.md") == start["questions"], "Question file changed")
    h = start["manifest_sha256"]
    manifest = checked_manifest(folder / "manifest.json") if replay else verify(start["snapshot"], expected=h)
    require(manifest["manifest_sha256"] == h, "Manifest digest mismatch")
    require(read(folder / "manifest.json") == manifest and
            start["inputs"] == {k: v["sha256"] for k, v in manifest["files"].items()},
            "Round manifest changed")
    ratifying = strict_final(plan) and n >= 3
    if strict_final(plan):
        expected = dict(read(run.parent / "final-meta.json")["panel_inputs"])
        require(start["round_id"] and all(start["round_id"] != read(
                run / f"round-{i}" / "start.json")["round_id"] for i in range(1, n)), "Repeated round ID")
        if ratifying:
            frozen = blueprint(folder / "reviewed")
            expected.update(hashes(frozen))
            if n == 4:
                require(frozen != blueprint(run / "round-3" / "reviewed"), "Unchanged return")
            if not replay:
                require(blueprint(run.parent) == frozen, "Blueprint changed during vote")
        require(start["inputs"] == expected, "Unexpected architecture inputs")
    elif n == 3 and (plan["architecture"] or plan.get("seven_roster_sha256")):
        name = "final-blueprint/02-master-architecture-spec-v1-0.md" if plan["architecture"] else "review-draft.md"
        require(content(folder / "reviewed-draft.md") == start["inputs"][name], "Draft changed")
    strict = bool(plan.get("seven_roster_sha256"))
    tasks = {b["attempts"][-1]["task_id"] for r in prior for b in r["ballots"].values()
             if strict and b["counted"]}
    eligible, ballots, findings, gaps = [], {}, {}, []
    for letter, seat in plan["seats"].items():
        stem = folder / f"seat-{letter}"
        attempts = read(stem.with_suffix(".json"))
        match = identity(seat, attempts, h)
        ballot = attempts[-1]
        ballots[letter] = {"identity": match, "attempts": attempts,
                           "counted": match != "DROPPED" and not seat["jester"],
                           "weight": 0 if match == "DROPPED" else seat["weight"]}
        if match == "DROPPED":
            gaps.append(letter)
            continue
        require(ballot.get("round_id") == start["round_id"], f"Stale or missing round ID for {letter}")
        if strict:
            task = ballot.get("task_id")
            require(isinstance(task, str) and task.strip() and task == task.strip() and task not in tasks,
                    f"Missing or duplicate task ID for {letter}")
            tasks.add(task)
            require(match == "MATCH" and ballot.get("provider") == seat["provider"]
                    and ballot.get("model") == seat["model"], f"Unverified identity for {letter}")
            choice = ballot.get("vote")
            require(isinstance(choice, str) and choice.strip()
                    and choice.strip().casefold() != "abstain", f"Missing vote for {letter}")
        answer = stem.with_suffix(".md").read_text(encoding="utf-8-sig").strip()
        require(answer, f"Empty answer for seat {letter}")
        if ratifying:
            require(choice in ("APPROVE", "CHANGES") and ballot.get("verdict", choice) == choice,
                    f"Missing or inconsistent blueprint vote for {letter}")
            lines = [line for line in answer.splitlines() if line.startswith("VOTE ")]
            require(lines == [f"VOTE {choice} {start['round_id']} {h}"] and lines[0] == answer.splitlines()[-1],
                    f"Recorded vote differs from the returned ballot for {letter}")
            require(choice != "APPROVE" or not any(f["severity"] in ("should", "blocker")
                    for f in ballot.get("findings", [])), f"Approval contradicts findings for {letter}")
        if seat["jester"]:
            ballots[letter]["display_vote"] = ballot.get("vote") or ballot.get("verdict") or "no vote stated"
            continue
        eligible.append(seat)
        if plan["tier"] != "full":
            require(ballot.get("verdict") in ("APPROVE", "CHANGES"), f"Missing verdict from {letter}")
        for item in ballot.get("findings", []):
            require(item["id"] and item["severity"] in ("blocker", "should", "nit") and
                    item["claim"].strip(), "Invalid finding")
            key = f"{letter}-{item['id']}"
            require(key not in findings, f"Duplicate finding {key}")
            findings[key] = dict(item, raised_by=letter, status="open")
    tally, agreement = tally_choices(plan["seats"], ballots)
    stuck = ""
    try:
        seat_check.quorum(plan["tier"], eligible, plan["required"])
    except ValueError as exc:
        stuck = str(exc)
    if plan["tier"] != "full" and any(not plan["seats"][k]["jester"] for k in gaps):
        stuck = "A required reviewer did not return a matching answer"
    ledger = {key: dict(entry) for key, entry in prior[-1]["ledger"].items()} if prior else {}
    for key, item in findings.items():
        old = ledger.get(key)
        if old and old["severity"] in ("blocker", "should"):
            require(old["severity"] == item["severity"], "Do not downgrade a finding")
        ledger[key] = item
    for letter, vote in ballots.items():
        if not vote["counted"]:
            continue
        for key in vote["attempts"][-1].get("resolved", []):
            require(key in ledger and key not in findings and ledger[key]["raised_by"] == letter,
                    f"Only the reporting seat can close its earlier finding: {key}")
            ledger[key].update(status="resolved", closed_by=letter, closed_round=n)
    result = dict(round=n, previous=fingerprint(prior), plan=fingerprint(plan),
                  manifest_before=h, manifest_after=manifest["manifest_sha256"],
                  base=manifest["base"], head=manifest["head"], ledger=ledger, gaps=gaps,
                  counted_voters=len(eligible), counted_makers=len({s["maker"] for s in eligible}),
                  advisory_weight=sum(entry["weight"] for entry in tally.values()), tally=tally,
                  joint_senior_choice=agreement,
                  ballots=ballots, stuck=stuck, files=inventory(folder))
    if replay:
        result["files"].pop("result.json")
    result["result_sha256"] = fingerprint(result)
    return result


def tally_choices(seats, ballots):
    """Only a shared, explicit choice earns the two half-vote bonuses."""
    choices, senior_votes = {}, {}
    for letter, response in ballots.items():
        response["weight"] = 0
        if not response["counted"]:
            continue
        answer = response["attempts"][-1]
        choice = answer.get("vote") or answer.get("verdict")
        if not choice:
            continue
        require(isinstance(choice, str) and 0 < len(choice.strip()) <= 120
                and len(choice.splitlines()) == 1, "One short advisory choice per seat")
        choice = choice.strip()
        if choice.casefold() == "abstain":
            continue
        choices[letter] = choice
        if seats[letter]["senior"] and response["identity"] == "MATCH" and answer.get("vote"):
            senior_votes[seats[letter]["family"]] = choice
    joint = senior_votes.get("astra")
    if joint != senior_votes.get("fable"):
        joint = None
    tally = {}
    for letter, choice in choices.items():
        weight = 1.5 if joint and seats[letter]["senior"] else 1
        ballots[letter]["weight"] = weight
        entry = tally.setdefault(choice, {"seats": 0, "weight": 0})
        entry["seats"] += 1
        entry["weight"] += weight
    return tally, joint


def close_margin(tally):
    totals = sorted((c["weight"] for c in tally.values()), reverse=True)
    return len(totals) > 1 and totals[0] - totals[1] <= 0.5


def refer(run, last, ruling, ledger, decision):
    path = run / "decision-request.json"
    replies = {}
    for label, ballot in last["ballots"].items():
        if ballot["counted"]:
            replies[label] = (run / f"round-{last['round']}" / f"seat-{label}.md").read_text(encoding="utf-8-sig")
    payload = dict(round_sha256=last["result_sha256"], options=last["tally"],
                   evidence=ruling["evidence"], findings=ledger, recommendations=replies,
                   proposed_ruling=ruling)
    request = dict(payload, request_id=fingerprint(payload))
    if not path.exists():
        require(decision is None, "Present the decision request first")
        save(path, request)
    require(read(path) == request, "Decision request or ruling changed")
    if decision is None:
        return None
    require(decision.get("request_id") == request["request_id"], "Stale operator decision")
    require(decision.get("choice") in last["tally"] and isinstance(decision.get("reason"), str)
            and decision["reason"].strip(), "Record the operator choice and reason")
    return {"request_id": request["request_id"], "choice": decision["choice"], "reason": decision["reason"]}


def comparison(run, number):
    draft = blueprint(run / "round-3" / "reviewed")
    final = blueprint(run / f"round-{number}" / "reviewed")
    live = blueprint(run.parent)
    require(live == final and hashes(live) == hashes(final),
            "Unapproved blueprint change. Use the authorized return if available, otherwise stop")
    return dict(reviewed=hashes(draft), proposed=hashes(final),
                changed=sorted(name for name in draft.keys() | final.keys() if draft.get(name) != final.get(name)))


def ratified(last, decision):
    if last["stuck"] or last["counted_voters"] != 7:
        return False
    if any(f["severity"] in ("blocker", "should") and f["status"] != "resolved"
           for f in last["ledger"].values()):
        return False
    if close_margin(last["tally"]):
        return bool(decision and decision["choice"] == "APPROVE")
    return max(last["tally"], key=lambda k: last["tally"][k]["weight"]) == "APPROVE"


def verify_ratification(run, plan, receipt, adjudication):
    """Replay recorded votes without reopening scratch snapshots or contacting providers."""
    rounds = history(run, plan, closed=True)
    n = len(rounds)
    require(n in (3, 4) and n == receipt["rounds"] and n <= plan["budget"]
            and not (run / f"round-{n+1}").exists(), "Incomplete or excessive ratification rounds")
    for index, result in enumerate(rounds):
        require(not result["stuck"] and result == collect(run, plan, rounds[:index], replay=True),
                f"Round {index+1} evidence disagrees with the record")
    last = rounds[-1]
    ruling = adjudication["ruling"]
    require(ruling["verdict"] == "APPROVE" and ruling["arbiter"] == plan["arbiter"]
            and ruling["evidence"].strip() and not ruling.get("disputes_after_two_replies")
            and adjudication["ledger"] == last["ledger"], "Inconsistent final ruling")
    decision = adjudication.get("operator_decision")
    if close_margin(last["tally"]):
        require(decision and (run / "decision-request.json").is_file()
                and refer(run, last, ruling, last["ledger"], decision) == decision,
                "Missing matching operator decision")
    else:
        require(decision is None and not (run / "decision-request.json").exists(), "Unexpected decision")
    require(ratified(last, decision), "Final vote or material findings block approval")
    require(adjudication["comparison"] == comparison(run, n)
            and receipt["approved_manifest"] == last["manifest_after"], "Approval covers different content")


def finish(run, ruling, decision=None):
    plan = read(run / "plan.json")
    rounds = history(run, plan)
    require(rounds, "No round completed")
    last = rounds[-1]
    full = plan["tier"] == "full"
    strict = strict_final(plan)
    number = len(rounds)
    compared = comparison(run, number) if strict and number >= 3 else None
    require(not (run / f"round-{len(rounds)+1}").exists(), "A round is still open")
    require(ruling["verdict"] in ("APPROVE", "CHANGES", "STUCK") and ruling["evidence"].strip(),
            "Name the ruling and tests the arbiter actually ran")
    require(ruling["arbiter"] == plan["arbiter"], "Arbiter changed")
    ledger = {k: dict(v) for k, v in last["ledger"].items()}
    if strict:
        require(not any(item["stuck"] for item in rounds[:-1]), "Review stopped before this round")
    if full:
        require(number == 3 or (strict and number == 4) or last["stuck"] or ruling["verdict"] == "STUCK",
                "The full council requires all three rounds")
        for key, reason in ruling.get("adjudicated", {}).items():
            require(key in ledger and reason.strip(), "Each ruling needs a finding ID and evidence")
            if not strict:
                ledger[key].update(status="adjudicated", closed_by=plan["arbiter"], evidence=reason)
    seniors = {}
    if full and not last["stuck"] and ruling["verdict"] != "STUCK":
        for label, seat in plan["seats"].items():
            if not seat["senior"] or not any(r["ballots"][label]["counted"] for r in rounds):
                continue
            response = ruling.get("senior_responses", {}).get(seat["family"], "")
            require(isinstance(response, str) and response.strip(),
                    f"Address the senior recommendation from {seat['family']} with evidence")
            seniors[seat["model"]] = response.strip()
    blockers = sum(v["severity"] == "blocker" and v["status"] == "open" for v in ledger.values())
    shoulds = sum(v["severity"] == "should" and v["status"] == "open" for v in ledger.values())
    verdict = ruling["verdict"]
    if last["stuck"] or ruling.get("disputes_after_two_replies"):
        verdict = "STUCK"
    elif not full and verdict != "STUCK" and (blockers or shoulds or any(
            b["attempts"][-1].get("verdict") != "APPROVE" for k, b in last["ballots"].items()
            if not plan["seats"][k]["jester"])):
        verdict = "STUCK" if len(rounds) == plan["budget"] else "CHANGES"
    elif (blockers or shoulds) and verdict == "APPROVE":
        verdict = "CHANGES"
    start = read(run / f"round-{number}" / "start.json")
    manifest = verify(start["snapshot"], expected=last["manifest_after"])
    h = manifest["manifest_sha256"]
    request = run / "decision-request.json"
    if full and number >= 3 and close_margin(last["tally"]) and verdict != "STUCK":
        decision = refer(run, last, ruling, ledger, decision)
        if decision is None:
            return f"DECISION_REQUIRED: ask the operator to choose an option from {request}"
        if decision["choice"].upper() in ("CHANGES", "STUCK", "REJECT"):
            verdict = "STUCK" if decision["choice"].upper() == "STUCK" else "CHANGES"
    else:
        require(decision is None, "No close decision requested")
    if strict and verdict == "APPROVE" and not ratified(last, decision):
        verdict = "CHANGES"
    header = (f"review-council: {verdict} tier={plan['tier']} run={run.name} "
              f"head={last['head'] or '-'} blockers={blockers} shoulds={shoulds}")
    report = [header, "", f"Arbiter: {plan['arbiter']}", f"Base: {last['base'] or '-'}",
              f"Manifest SHA-256: {h}", "", ruling["evidence"], "", last["stuck"]]
    if decision:
        report += ["## Operator decision", "", decision["choice"], decision["reason"], decision["request_id"]]
    report += ["## Eligibility", "", *plan["warnings"]]
    report += [f"- {s['model']} excluded — {s['reason']}" for s in plan["dropped"]]
    for seat in plan["seats"].values():
        if seat["wrote_round"] or seat["same_as_arbiter"]:
            report.append(f"- {seat['model']} — author overlap {seat['wrote_round']}, "
                          f"arbiter overlap {seat['same_as_arbiter']}")
    if plan.get("seven_roster_sha256"):
        report += ["Seven voting seats required. Astra and Fable share a bonus only on agreement. No Jester.",
                   "Roster SHA-256: " + plan["seven_roster_sha256"], ""]
    if seniors:
        report += ["## Senior recommendations", "",
                   "Astra and Fable each count 1.5 only for a joint choice. Evidence governs the ruling.", ""]
        report.extend(f"- {model} — {response}" for model, response in seniors.items())
        report.append("")
    for r in rounds:
        report.extend([f"## Round {r['round']}", "", f"Input: {r['manifest_before']}", ""])
        report.append(f"Counted reviewers: {r['counted_voters']} from {r['counted_makers']} makers. "
                      f"Advisory weight: {r['advisory_weight']}.")
        report.append("")
        report.append("Joint senior choice: " + (r.get("joint_senior_choice") or "none, no bonus") + "\n")
        weights = [c["weight"] for c in r["tally"].values()]
        if weights and weights.count(max(weights)) > 1:
            report += ["Advisory tie. Preserve dissent and evidence.", ""]
        if full and close_margin(r["tally"]):
            report.append("Close result. " + ("Operator decision required before approval."
                                             if r["round"] == number else "Cross-examine the split."))
        for choice, counts in r["tally"].items():
            report.append(f"    {choice} — {counts['seats']} members, advisory weight {counts['weight']}")
        report.append("")
        for letter, item in r["ballots"].items():
            b = item["attempts"][-1]
            if plan["seats"][letter]["jester"]:
                report.append(f"- {letter} {plan['seats'][letter]['model']} / {b.get('effort') or 'unverified'}"
                              f" — {item['identity']} — Jester, weight 0")
                continue
            report.append(f"- {letter} {b.get('model') or 'no return'} / {b.get('effort') or 'unverified'}"
                          f" — {item['identity']} — {b.get('vote') or b.get('verdict') or 'advisory'} — weight {item['weight']}")
    if strict:
        report += ["", "## Blueprint votes and dissent", ""]
        for item in rounds[2:]:
            for label, ballot in item["ballots"].items():
                if ballot["counted"]:
                    path = run / f"round-{item['round']}" / f"seat-{label}.md"
                    report.append(f"- Round {item['round']} {label} {ballot['attempts'][-1]['vote']} "
                                  f"({path.relative_to(run).as_posix()})")
        if compared:
            report += ["", "## Reviewed and proposed bytes (SHA-256)", ""]
            for name in sorted(compared["reviewed"].keys() | compared["proposed"].keys()):
                report.append(f"- {name} {compared['reviewed'].get(name, 'absent')} "
                              f"to {compared['proposed'].get(name, 'absent')}")
            report += ["", "Changed files — " + (", ".join(compared["changed"]) or "none")]
        report += ["", "## Arbiter dispositions", ""]
        report.extend([f"- {k} — {v}" for k, v in ruling.get("adjudicated", {}).items()] or ["None"])
        for status, title in (("resolved", "Resolved by reviewers"), ("open", "Outstanding")):
            report += ["", "## " + title, ""]
            report.extend([f"- {k} — {v['claim']}" for k, v in ledger.items() if v["status"] == status] or ["None"])
        report += ["", "## Approval", "", f"Approved manifest {h}" if verdict == "APPROVE"
                   else f"UNAPPROVED — {verdict}. This run is closed."]
    report += ["", "## Findings", ""]
    report += [f"- {key} [{f['severity']}] {f['claim']} — {f['status']}" for key, f in ledger.items()]
    report += [f"- {key} ruling by {f['closed_by']} — {f['evidence']}"
               for key, f in ledger.items() if f["status"] == "adjudicated"]
    if not ledger:
        report.append("No findings recorded.")
    for letter, seat in plan["seats"].items():
        if not seat["jester"]:
            continue
        report += ["", "## The Jester’s gallery", "",
                   f"{seat['model']} has a voice and a display vote. Weight 0. Excluded from quorum and rulings."]
        for r in rounds:
            item = r["ballots"][letter]
            report += ["", f"### Round {r['round']}", ""]
            if item["identity"] == "DROPPED":
                report.append("No verified reply.")
            else:
                path = run / f"round-{r['round']}" / f"seat-{letter}.md"
                report.append("    Vote (uncounted) " + " ".join(str(item["display_vote"]).split()))
                report.extend("    " + line for line in path.read_text(encoding="utf-8-sig").splitlines())
    report += ["", "See plan.json for eligibility and the round records for evidence and gaps."]
    save(run / "adjudication.json", dict(ruling=ruling, ledger=ledger, verdict=verdict, operator_decision=decision, comparison=compared))
    with (run / "report.md").open("x", encoding="utf-8", newline="\n") as file:
        file.write("\n".join(report) + "\n")
    if verdict == "APPROVE" and not full:
        (run / "review").mkdir()
        save(run / "review" / "manifest.json", manifest)
        save(run / "review" / "verdict.json", dict(verdict=verdict, manifest_sha256=h))
    receipt = dict(schema="review-council/1", tier=plan["tier"], architecture=plan["architecture"],
                   arbiter=plan["arbiter"], verdict=verdict, rounds=number, files=inventory(run))
    if strict:
        receipt.update(schema="review-council/2", approved_manifest=h if verdict == "APPROVE" else None)
    save(run / "receipt.json", receipt)
    return header


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["roster", "plan", "init", "prepare", "seal", "finish"])
    p.add_argument("--run", type=Path)
    p.add_argument("--capabilities", type=Path)
    p.add_argument("--tier", choices=["loop", "panel", "full"], default="panel")
    p.add_argument("--author", action="append", default=[])
    p.add_argument("--arbiter")
    p.add_argument("--exclude", action="append", default=[])
    p.add_argument("--sol", action="store_true")
    p.add_argument("--jester", action="store_true")
    p.add_argument("--architecture", action="store_true")
    p.add_argument("--allow-return", action="store_true", help="Authorize one changed seven-seat blueprint return")
    p.add_argument("--seven-roster", type=Path, help="Seven-family TOML for full review only")
    p.add_argument("--require-all", action="store_true", help="Require every voting model in the roster")
    p.add_argument("--require-voters", type=int, default=0)
    p.add_argument("--risk", choices=seat_check.RISKS, help="Loop-only extended budget for evidenced risks")
    p.add_argument("--snapshot", type=Path)
    p.add_argument("--questions", type=Path)
    p.add_argument("--ruling", type=Path)
    p.add_argument("--decision", type=Path, help="Operator response to a close final vote")
    args = p.parse_args()
    if (args.seven_roster or args.allow_return) and args.action not in ("plan", "init"):
        p.error("--seven-roster and --allow-return are for plan and init only")
    if args.action == "roster":
        if not args.capabilities:
            p.error("Provide a fresh --capabilities file")
        print(json.dumps(seat_check.roster_view(read(args.capabilities)), indent=2))
        return 0
    if args.action != "plan" and not args.run:
        p.error("--run is required")
    run = args.run.resolve() if args.run else None
    if args.action in ("plan", "init"):
        if not args.arbiter or not args.capabilities:
            p.error("Provide --arbiter, --capabilities and --author for every author")
        kw = dict(tier=args.tier, authors=args.author, arbiter=args.arbiter,
                  architecture=args.architecture, excluded=args.exclude, sol=args.sol, jester=args.jester,
                  required=args.require_voters, risk=args.risk, require_all=args.require_all,
                  seven_roster_path=args.seven_roster, allow_return=args.allow_return)
        caps = read(args.capabilities)
        if args.action == "init":
            result = initialize(run, caps, **kw)
        else:
            result = seat_check.plan(caps, **kw)
        print(json.dumps(result, indent=2))
    elif args.action == "prepare":
        if not args.snapshot or not args.questions:
            p.error("Provide --snapshot and --questions")
        print(prepare(run, args.snapshot, args.questions))
    elif args.action == "seal":
        r = seal_round(run)
        print(r["stuck"] or f"ROUND_VERIFIED {r['round']} {r['manifest_after']}")
        if strict_final(read(run / "plan.json")):
            print("UNAPPROVED: review stopped" if r["stuck"] else
                  "Collection only. No approval until finish and final verification.")
        return int(bool(r["stuck"]))
    else:
        if not args.ruling:
            p.error("Provide --ruling")
        output = finish(run, read(args.ruling), read(args.decision) if args.decision else None)
        print(output)
        if output.startswith("DECISION_REQUIRED"):
            return 2
        if strict_final(read(run / "plan.json")) and not output.startswith("review-council: APPROVE "):
            print("UNAPPROVED: no seal. The run is closed.")
            return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(cli())
    except (ValueError, KeyError, OSError, TypeError, IndexError, AttributeError) as error:
        sys.exit(f"ERROR: INCOMPLETE, no approval issued. {error}")
