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
    "sonnet": r"claude-sonnet-(\d+(?:[-.]\d+){0,2})",
    "haiku": r"claude-haiku-(\d+(?:[-.]\d+){0,2})",
    "carbon": r"gemini-(\d+(?:\.\d+){0,2})-carbon",
    "wonder": r"muse-wonder-(\d+(?:\.\d+){0,2})",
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


SENIORS = {"astra", "fable"}
# A lower bound prevents downgrades when a provider only advertises legacy releases.
MINIMUM = {"astra": (6, 3), "fable": (5, 2), "opus": (5, 5), "neon": (4,),
           "sol": (6, 2), "grok": (4, 7)}


def latest(capabilities, seat):
    family = seat["family"]
    if family not in FAMILY:
        raise ValueError(f"Excluded or unknown family: {family}")
    providers = [p for p in capabilities["providers"] if p["providerInstanceId"] == seat["provider"]]
    if len(providers) > 1:
        raise ValueError("Ambiguous provider catalog")
    options = {}
    for item in providers[0]["models"] if providers else []:
        release = version(family, item["id"])
        if release and release >= MINIMUM.get(family, (0,)):
            if item["id"] in options:
                raise ValueError("Duplicate catalog ID")
            options[item["id"]] = release
    candidates = [k for k, val in options.items() if val == max(options.values())]
    if len(candidates) > 1:
        raise ValueError(f"Ambiguous release for {family}: {candidates}")
    model = candidates[0] if candidates else None
    return dict(seat, model=model, maker=maker(model), senior=family in SENIORS,
                jester=family == "grok", weight=0 if family == "grok" else 1.5 if family in SENIORS else 1,
                available=bool(model and available(capabilities, dict(seat, model=model))))


def roster_view(capabilities, roster=None):
    path = Path(roster) if roster else REF / "roster.toml"
    return resolve(tomllib.loads(path.read_text(encoding="utf-8-sig"))["seat"], capabilities)


def resolve(rows, capabilities, strict=False):
    seen, result = set(), []
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"family", "provider", "option", "effort"}
                or not all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", x)
                           for x in row.values())):
            raise ValueError("Use family, provider, option and effort only. Replace versioned seat files.")
        if strict and any(blocked(x) for x in row.values()):
            raise ValueError("Excluded family or route")
        if row["family"] in seen:
            raise ValueError("Duplicate model family")
        seen.add(row["family"])
        result.append(latest(capabilities, row))
    if strict and not SENIORS <= seen:
        raise ValueError("Include both senior families, Astra and Fable")
    return result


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
    """Bind the family policy to the arena, then freeze the resolved IDs in plan.json."""
    raw = Path(path).read_bytes()
    data = tomllib.loads(raw.decode("utf-8-sig"))
    if set(data) != {"seat"} or not isinstance(data["seat"], list) or len(data["seat"]) != 7:
        raise ValueError("Provide exactly seven voting seats")
    return hashlib.sha256(raw).hexdigest(), resolve(data["seat"], capabilities, strict=True)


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
         sol=False, jester=False, required=0, roster=None, risk=None, require_all=False, seven_roster_path=None,
         allow_return=False):
    if allow_return and not (architecture and seven_roster_path and tier == "full"):
        raise ValueError("A return pass requires a seven-seat architecture final")
    if risk and (tier != "loop" or risk not in RISKS):
        raise ValueError("Extended review is only for a specified high-risk loop")
    if any(os.environ.get(key, "").lower().startswith("w-") for key in ("USERNAME", "USER")):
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
    ids = [canon(s["model"]) for s in rows if s["model"]]
    if len(set(ids)) != len(ids):
        raise ValueError("Repeated model in roster")
    if sum(bool(s.get("jester")) for s in rows) > 1 or len(rows) > 26:
        raise ValueError("Only one nonvoting challenger is supported")
    if blocked(arbiter):
        raise ValueError("The Jester cannot arbitrate")
    if require_all:
        if required:
            raise ValueError("Specify --require-all or --require-voters, not both")
        required = sum(not s.get("jester") for s in rows)
    dropped, voters, extra = [], [], []
    for s in rows:
        model = s["model"] or s["family"]
        origin = maker(model)
        is_jester = s.get("jester", False)
        reason = None
        if is_jester and not (tier == "full" or (tier == "panel" and jester)):
            continue
        if sol and s["family"] != "sol":
            continue
        if not s["model"]:
            reason = "no eligible release in assigned provider catalog"
        elif roster_hash and canon(model) in names:
            reason = "design author conflict"
        elif roster_hash and canon(model) == canon(arbiter):
            reason = "arbiter conflict"
        elif not origin:
            reason = "unknown maker"
        elif any(value.casefold() in {e.casefold() for e in excluded}
                 for value in (model, s["family"], origin, s["provider"])):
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
    return dict(catalog_sha256=hashlib.sha256(json.dumps(capabilities, sort_keys=True).encode()).hexdigest(),
                seven_roster_sha256=roster_hash, tier=actual, requested_tier=tier, architecture=architecture, required=required,
                voters=len(voters), makers=len({v["maker"] for v in voters}), members=len(selected),
                maximum_advisory_weight=sum(s["weight"] for s in voters) if
                all(any(s["family"] == name for s in voters) for name in ("astra", "fable")) else len(voters),
                risk=risk, budget=5 if risk else 4 if allow_return else 3,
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
