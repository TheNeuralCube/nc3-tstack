"""Resolve maker, seat eligibility and actual response identity without contacting a model."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import re
import sys
import tomllib

RISKS = ("security", "permissions", "auth", "data-loss", "concurrency")
REF = Path(__file__).resolve().parents[1] / "references"
MAKERS = tomllib.loads((REF / "makers.toml").read_text(encoding="utf-8-sig"))["maker"]


def maker(model):
    value = (model or "").strip().casefold()
    for name, aliases in MAKERS.items():
        for alias in aliases:
            if alias.endswith("-") and value.startswith(alias.casefold()):
                return name
            if re.search(r"(?<!\w)" + re.escape(alias.casefold()) + r"(?!\w)", value):
                return name
    return None


def canon(model):
    return re.sub(r"[^a-z0-9]+", "-", model.casefold()).strip("-")


def check(model, effort, actual, actual_effort=None):
    if not maker(model) or actual not in (model, f"{model}-{effort}"):
        return "MISMATCH"
    if actual_effort is None or actual_effort == "":
        return "MATCH effort unverified"
    return "MATCH" if effort == actual_effort else "MISMATCH"


# Match the whole ID. Previews, routers and similarly named variants are distinct.
FAMILY = {
    "astra": r"gpt-(\d+(?:\.\d+){0,2})-astra",
    "fable": r"claude-fable-(\d+(?:[-.]\d+){0,2})",
    "neon": r"gemini-(\d+(?:\.\d+){0,2})-neon",
    "opus": r"claude-opus-(\d+(?:[-.]\d+){0,2})",
    "sol": r"gpt-(\d+(?:\.\d+){0,2})-sol",
    "grok": r"grok-(\d+(?:\.\d+){0,2})",
}


def version(family, model):
    match = re.fullmatch(FAMILY[family], model)
    if not match:
        return None
    parts = tuple(int(part) for part in re.split(r"[-.]", match[1]))
    if any(n > 999 for n in parts):  # never interpret a dated build suffix as a release
        return None
    return parts + (0,) * (3 - len(parts))


def latest(capabilities, seat):
    family = seat["family"]
    floor = version(family, seat["model"])
    if floor is None:
        raise ValueError(f"Invalid version floor for {family}")
    options = {seat["model"]: floor}
    for provider in capabilities.get("providers", []):
        if provider["providerInstanceId"] != seat["provider"]:
            continue
        for item in provider.get("models", []):
            v = version(family, item["id"])
            if v and v >= floor:
                options[item["id"]] = v
    selected = max(options, key=options.get)
    return dict(seat, model=selected, floor=seat["model"], senior=seat.get("senior", False),
                jester=seat.get("jester", False),
                weight=0 if seat.get("jester") else 2 if seat.get("senior") else 1)


def roster_view(capabilities, roster=None):
    path = Path(roster) if roster else REF / "roster.toml"
    base = tomllib.loads(path.read_text(encoding="utf-8-sig"))["seat"]
    if len({s["family"] for s in base}) != len(base):
        raise ValueError("Duplicate model family")
    return [dict(s, available=available(capabilities, s), maker=maker(s["model"]))
            for s in (latest(capabilities, row) for row in base)]


def available(capabilities, seat):
    providers = capabilities.get("providers", [])
    for p in providers:
        if p["providerInstanceId"] != seat["provider"]:
            continue
        if not p.get("canRunChildTask", True) or not p.get("canRunCrossProviderChildTask", True):
            return False
        for m in p.get("models", []):
            if m["id"] == seat["model"]:
                return any(o["id"] == seat["option"] and seat["effort"] in o["values"]
                           for o in m.get("options", []))
    return False


def seven_roster(path, capabilities):
    """An explicit exact-ID policy. Never fill a missing place from the default roster."""
    raw = Path(path).read_bytes()
    data = tomllib.loads(raw.decode("utf-8-sig"))
    if set(data) != {"seat"} or not isinstance(data["seat"], list) or len(data["seat"]) != 7:
        raise ValueError("Provide exactly seven voting seats")
    rows = []
    for row in data["seat"]:
        if (not isinstance(row, dict) or set(row) != {"model", "provider", "option", "effort"}
                or not all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", x)
                           for x in row.values())):
            raise ValueError("Each seat needs only model, provider, option and effort")
        model = row["model"]
        origin = maker(model)
        if (not exact_id(model) or any(blocked(x) for x in row.values())):
            raise ValueError(f"Excluded or unrecognized model or route: {model}")
        rows.append(dict(row, maker=origin, floor=model, family=model, weight=1, senior=False,
                         jester=False, available=available(capabilities, row)))
    if len({canon(s["model"]) for s in rows}) != 7:
        raise ValueError("Duplicate voting model in seven-seat roster")
    return hashlib.sha256(raw).hexdigest(), rows


def blocked(value):
    return bool(re.search(r"grok|xai", value, re.I))


def exact_id(model):
    return (re.fullmatch(r"(?:gpt|claude|gemini|muse)-[a-z0-9][a-z0-9.-]*", model)
            and any(c.isdigit() for c in model)
            and not re.search(r"-(latest|preview|high|xhigh|medium|low)$", model)
            and not blocked(model))


def quorum(tier, seats, required=0):
    voters = [s for s in seats if not s.get("jester")]
    if len({s["model"] for s in voters}) != len(voters):
        raise ValueError("Duplicate voting model")
    makers = {s["maker"] for s in voters}
    if tier == "full" and (len(voters) < max(4, required) or len(makers) < 3):
        raise ValueError(f"NO_QUORUM: {len(voters)} voters from {len(makers)} makers, "
                         f"need {max(4, required)} voters from at least 3 makers")
    if not voters:
        raise ValueError("NO_QUORUM: no voting seat")


def plan(capabilities, *, tier, authors, arbiter, architecture=False, excluded=(),
         sol=False, jester=False, required=0, roster=None, risk=None, require_all=False, seven_roster_path=None):
    if risk and (tier != "loop" or risk not in RISKS):
        raise ValueError("Extended review is only for a specified high-risk loop")
    if os.environ.get("USERNAME", "").lower().startswith("w-"):
        raise ValueError("Worker: review vendor policy is not configured")
    if tier not in {"loop", "panel", "full"} or (architecture and tier != "full"):
        raise ValueError("Architecture finals require the full tier")
    if (sol and tier != "loop") or ((required or require_all) and tier != "full") or required < 0:
        raise ValueError("Use --sol with loop and --require-voters with full")
    if not authors or not arbiter.strip():
        raise ValueError("List authors and arbiter explicitly")
    names = {canon(a) for a in authors}
    by_maker = {maker(a) for a in authors}
    warnings = []
    if None in by_maker:
        if tier == "full":
            raise ValueError("Unresolved author maker: identify each model before a full review")
        warnings.append("Unknown author maker")
    banned = set() if architecture else by_maker - {None}
    if tier == "full" and (not maker(arbiter) or maker(arbiter) in banned or canon(arbiter) in names):
        raise ValueError("Independent arbiter required")
    roster_hash = None
    if seven_roster_path is not None:
        if tier != "full" or jester or roster or required not in (0, 7):
            raise ValueError("The seven-seat profile requires full tier, seven voters and no Jester")
        if not all(exact_id(x) for x in [*authors, arbiter]):
            raise ValueError("Seven-seat review needs exact eligible author and arbiter model IDs")
        roster_hash, rows = seven_roster(seven_roster_path, capabilities)
        required, require_all = 7, False
    else:
        rows = roster_view(capabilities, roster)
    if len({canon(s["model"]) for s in rows}) != len(rows):
        raise ValueError("Repeated model in roster")
    if sum(bool(s.get("jester")) for s in rows) > 1 or len(rows) > 26:
        raise ValueError("Only one nonvoting challenger is supported")
    if any(s["jester"] and version(s["family"], arbiter) is not None for s in rows):
        raise ValueError("The Jester cannot arbitrate")
    if require_all:
        if required:
            raise ValueError("Specify --require-all or --require-voters, not both")
        required = sum(not s.get("jester") for s in rows)
    dropped, voters, extra = [], [], []
    for s in rows:
        model = s["model"]
        origin = maker(model)
        is_jester = s.get("jester", False)
        reason = None
        if is_jester and not (tier == "full" or (tier == "panel" and jester)):
            continue
        if sol and s["family"] != "sol":
            continue
        if roster_hash and canon(model) in names:
            reason = "design author conflict"
        elif roster_hash and canon(model) == canon(arbiter):
            reason = "arbiter conflict"
        elif not origin:
            reason = "unknown maker"
        elif any(value.casefold() in {e.casefold() for e in excluded}
                 for value in (model, s["floor"], s["family"], origin, s["provider"])):
            reason = "excluded by operator or scope"
        elif origin in banned:
            reason = "author's maker"
        elif is_jester and architecture and canon(model) in names:
            reason = "challenger wrote a design"
        elif not s["available"]:
            reason = "exact provider, model or effort unavailable"
        if reason:
            dropped.append({"model": model, "reason": reason})
            continue
        seat = dict(s, wrote_round=canon(model) in names,
                    same_as_arbiter=canon(model) == canon(arbiter))
        if is_jester:
            extra.append(seat)
        elif tier == "full" or (tier == "loop" and not voters) or (
                tier == "panel" and len(voters) < 3 and origin not in {v["maker"] for v in voters}):
            voters.append(seat)
    if sol and not voters:
        raise ValueError("Requested Sol is barred or unavailable: " + str(dropped))
    try:
        quorum(tier, voters, required)
    except ValueError as exc:
        raise ValueError(f"{exc}. Excluded: {dropped}") from exc
    actual = tier
    if tier == "panel" and len(voters) < 3:
        actual = "loop" if len(voters) == 1 else "panel"
        warnings.append(f"Panel shortfall: {len(voters)} eligible maker(s), running {actual}")
    selected = voters + (extra if actual != "loop" else [])
    if tier == "full":
        random.SystemRandom().shuffle(selected)
    return dict(seven_roster_sha256=roster_hash, tier=actual, requested_tier=tier, architecture=architecture, required=required,
                voters=len(voters), makers=len({v["maker"] for v in voters}), members=len(selected),
                advisory_weight=sum(s["weight"] for s in voters),
                risk=risk, budget=5 if risk else 3,
                authors=[dict(model=a, maker=maker(a)) for a in authors], arbiter=arbiter,
                arbiter_is_author=canon(arbiter) in names, barred=sorted(banned),
                exclusions=list(excluded), dropped=dropped, warnings=warnings,
                seats={chr(65+i): s for i, s in enumerate(selected)})


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("requested")
    p.add_argument("effort")
    p.add_argument("returned")
    p.add_argument("--returned-effort")
    args = p.parse_args()
    result = check(args.requested, args.effort, args.returned, args.returned_effort)
    print(result)
    return int(result == "MISMATCH")


if __name__ == "__main__":
    sys.exit(cli())
