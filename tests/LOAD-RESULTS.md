# Host load observations

The package tests exercise installed files in isolated layouts. Actual discovery, precedence and activation require independent host events. No host model was invoked during the offline build.

| Host | CLI | T3 | Bare launch |
|---|---|---|---|
| Claude Code | NOT_RUN | NOT_RUN | NOT_RUN |
| Codex | NOT_RUN | NOT_RUN | NOT_RUN |
| Antigravity | NOT_RUN | NOT_RUN | NOT_RUN |
| Cursor | NOT_RUN | NOT_RUN | NOT_RUN |
| Muse | NOT_RUN | NOT_RUN | NOT_RUN |

Use isolated disposable profiles and fictional leaves only. For each applicable skill and path, record a listed leaf, an absent entry and a same-name shadow in the isolated home. Never point at a personal installation. Capture both the source and all tool attempts including denials. Remove sensitive path components before storing evidence.

Pass an array of normalized observations to python -B tests/load_probe.py FILE. Example entry below is fictional.

    {"name":"nc3-delivery-file-pr-skill","host":"Codex","path":"CLI","case":"listed",
     "isolated":true,"binary":"fixture","version":"1","status":"completed","source":"leaf",
     "directories":["fixture/skills"],"stamps":["nc3-tstack file-pr 0.4.0"],"outward_calls":[]}

For absent, source must be null and stamps empty. For shadow, report leaf or home. Missing evidence exits 3. A mismatch exits 1. Report unsupported paths explicitly and keep those rows unverified. The replay helper checks the normalized records. The observer verifies actual isolation and complete capture.

For route classification use python -B tests/run_triggers.py --matrix. To also inspect recorded tool events, add --events DIRECTORY with 01.jsonl, 02.jsonl and so on, ordered by the corpus then the generated cases. Host execution is a separate operation. Empty files cannot prove inactivity.
