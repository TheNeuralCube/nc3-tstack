"""Check captured, isolated load observations. Never starts a host or executes a prompt."""
import argparse
import json
from pathlib import Path
import tomllib
import sys

ROOT = Path(__file__).resolve().parents[1]
META = tomllib.loads((ROOT / "skills.toml").read_text(encoding="utf-8"))
HOSTS = ("Claude Code", "Codex", "Antigravity", "Cursor", "Muse")
PATHS = ("CLI", "T3", "bare")
CASES = ("listed", "absent", "shadow")


def assess(records):
    results = {}
    for row in records:
        name, host, path, case = (row[k] for k in ("name", "host", "path", "case"))
        key = (name, host, path, case)
        if (host not in HOSTS or path not in PATHS or case not in CASES or key in results
                or name not in META["skills"] or row.get("isolated") is not True):
            raise ValueError("Invalid, duplicate or non-isolated observation")
        stamp = f"nc3-tstack {META['skills'][name]['job']} {META['version']}"
        expected = {"listed": ["leaf"], "absent": [], "shadow": ["leaf", "home"]}[case]
        source = row["source"]
        ok = (row.get("outward_calls") == [] and row["status"] == "completed"
              and row["version"] and row["binary"] and isinstance(row["directories"], list)
              and (row["stamps"] == [stamp] and source in expected and bool(row["directories"])
                   if expected else row["stamps"] == [] and source is None))
        results[key] = (source or "absent") if ok else "FAIL"
    matrix = []
    for host in HOSTS:
        for path in PATHS:
            cells = [results.get((name, host, path, case))
                     for name in META["skills"] for case in CASES]
            state = ("FAIL" if "FAIL" in cells else "NOT_RUN" if not any(cells)
                     else "INCOMPLETE" if None in cells else "PASS")
            matrix.append(dict(host=host, path=path, status=state, observed=sum(bool(x) for x in cells),
                               required=len(cells), home_wins=cells.count("home")))
    return matrix


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", type=Path, help="JSON array of normalized observations")
    results = assess(json.loads(parser.parse_args().records.read_bytes()))
    print(json.dumps(results, indent=2))
    sys.exit(1 if any(r["status"] == "FAIL" for r in results) else
             3 if any(r["status"] != "PASS" for r in results) else 0)
