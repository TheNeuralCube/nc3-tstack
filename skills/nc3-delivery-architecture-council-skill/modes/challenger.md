# Blind challenger

Use a new session and one explicitly authorized model. The gate enforces sequencing. It cannot make a previously informed model independent. Disclose any prior exposure and stop before starting. Read the current question, not earlier decisions. Use the installed script as `$gate` and a new or ready arena as `$arena`. Run each command separately and stop on a nonzero exit.

```powershell
python -B $gate init --arena $arena --provider $provider --maker $maker --model $model --harness $harness
```

Use the exact returned model identity, its maker from Review Council's makers.toml, provider instance and harness. Use the printed round directory as `$rd`. Until the blind lock succeeds, do not open, list or extract `council-vault.zip`. No directory-wide searches, earlier sessions, external evidence or other answers. Read the named brief and permitted read-only `AUDIT_TARGET`. A missing target means brief only. Never open `PRIVATE_PATHS` with any tool, including Git history. Use isolated synthetic checks in approved scratch. Respect any narrower access limits.

## Before sealing

Write both documents in the printed directory. Each needs at least 2,500 UTF-8 bytes within the configured word caps. Use evidence, not padding. If evidence is insufficient, report the gap.

- **01-blind-audit.md** — headings Empirical Evidence, Root-Cause Failure Modes, What Worked and Extraction & Salvage Map. Show reproducible observations, source locations, failure mechanisms, useful components and what to rebuild. Distinguish assumptions from observed facts.
- **02-blind-design-spec.md** — include every `question.blind_headings` label verbatim as a Markdown heading. Cover every axis, alternatives, uncertainty, implementation, acceptance and reversal. Follow the arena's citation count and source limits. With required sources and failed permitted access, record `WEB_ACCESS_UNAVAILABLE` and what remains unverified. Never invent sources.

```powershell
python -B $gate lock-blind --round-dir $rd
```

Stop if the gate fails. Only after success read the files printed as `READ_ALLOWED`. The first two documents are now frozen. A broken blindfold is a limitation to report.

## After sealing

Each additional document needs at least 2,000 UTF-8 bytes within the caps.

**03-comparison-and-critique.md** needs Convergences, Blind Spots, Post-Seal Verification, Head-to-Head Comparison, Disputed Claims and Pruning. With prior material, recheck at least the configured number of claims in a table `Claim | Source | How checked | Result`. Use `Axis | Alternative | Verdict` or more columns, one row per axis for Head-to-Head Comparison. With no earlier design state that and compare to a named alternative. Use `ID | Claim in dispute | Positions | Test that settles it | Result so far`, IDs D-NN-1 onward for round NN, results beginning TESTED or NOT RUN. If none, write “No disputed claims.”

**04-merged-consensus-spec.md** opens with Decision Table after the title. Use one row per declared axis. Begin the first cell with its exact ID, e.g. `1. Correctness`. Escape pipes in cells. Every cell needs a concrete value.

| Axis | Mechanism | Source | Replaces | Evidence | Reversal test |
|---|---|---|---|---|---|
| 1. Correctness | Append-only edits | PRIOR R01 | Last writer wins | ASSERTED pending replay | Two accepted edits cannot both be recovered |

Use `PRIOR Rnn`, `HYBRID Rnn+Rmm` or `NEW` for provenance. Begin evidence with `TESTED` or `ASSERTED`. The challenger may also use `MINE`. Follow with the design, Pick-and-Choose Provenance Ledger and Operator Taste Forks. List one to five numbered forks or “No open forks.”

Optional `05-summary.html` goes above the decision table. Use an offline HTML fragment with no scripts, external resources, head or body. Use text at least 18px and the theme variables `--cb-plane`, `--cb-surface`, `--cb-surface2`, `--cb-ink`, `--cb-ink2`, `--cb-line`, `--cb-accent`, `--cb-on-accent`, `--cb-note-bg` and `--cb-note-line`.

```powershell
python -B $gate render --round-dir $rd
python -B $gate verify --round-dir $rd
python -B $gate close --round-dir $rd
```

Check each result before continuing. Close only after verification passes. Report the round, seal, warnings and offline page. Do not start another challenger or judge the final pass.
