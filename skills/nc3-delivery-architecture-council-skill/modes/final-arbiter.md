# Independent final arbiter

Use a fresh model that never authored a design. Set `$gate` to this skill's installed `council_gate.py` and `$arena` to the named folder. Check every exit. Run status before initializing. Stop if any seal fails, the vault is occupied, a round is open or the final already exists. Use `where --final` to resume your own work.

```powershell
python -B $gate status --arena $arena
python -B $gate init-final --arena $arena --provider $provider --maker $maker --model $model --harness $harness
```

Record same-maker overlap and any legacy, broken isolation or unavailable-source warnings. A different provider cannot confer independence. Read only the listed brief, rubric, operator decisions and round documents, including the blind designs. Keep the audit target read-only and respect PRIVATE_PATHS in all tools. No prior answers outside this arena.

## The three rounds

Invoke `nc3-delivery-review-council-skill`, full tier, architecture mode. Follow its run procedure. Set the run to `final-blueprint/panel` under this arena. Use the exact author IDs in final-meta.json and identify any older author missing from that list before seating. Only authorized models may run. If the question pins seven voters, pass the matching file with `--seven-roster` to plan and init. Require seven distinct voters each round. Resolve each family at run start. Astra and Fable each count 1.5 only when both verified ballots explicitly choose the same option in that round. Otherwise each cast vote counts 1. A missing vote or abstention contributes zero. Address both seniors with evidence. Omit Grok and the Jester gallery. Skip the following default rules.

**Default only.** The full tier requires at least four voting seats from three makers per round, or every voting model if the operator requests the full roster. Grok is the Jester. Display the commentary and symbolic vote separately at weight zero, excluded from quorum, evidence, decisions and vetoes. Never substitute a model or write a seat's answer yourself.

**Default only.** Use the current named model families from the companion roster. At the start, resolve each family to its newest released version offered by its assigned provider. Freeze those IDs and efforts across all rounds. Astra and Fable each count 1.5 only when both verified ballots explicitly choose the same option in that round. Otherwise each cast vote counts 1. A missing vote or abstention contributes zero. Address each returned senior opinion in `senior_responses` and the final log, with the evidence behind acceptance or rejection. Count a senior once for quorum. The five voting seats come from three makers. Do not count Grok as a fourth maker.

1. Pin just the allowed corpus in a separate snapshot. Send independent questions without earlier replies. Weigh evidence by maker. Discount self-assessments and agreement with the arbiter's own model.
2. Cross-examine disputed alternatives without identities or counts. Rerun decisive tests in approved scratch. Use the question rubric, account for extra information later challengers had, and settle by merit. Every factual finding is TESTED or ASSERTED. Untestable disagreements carry an explicit risk. Apply confirmed operator decisions without reopening them.
3. Write the draft below. Prepare a new snapshot including the draft. Request the independent challenge, seal the round and finish the panel before revising the pinned draft. The arbiter rules on every material finding from the counted seats. On the default roster preserve the Jester’s commentary and uncounted vote separately for the operator. An unfinished or STUCK review blocks closure. Preserve the final report, ledger and receipt.

Stop before closure on DECISION_REQUIRED. Present both leading choices and the disputed evidence to the operator. Resume only on their explicit answer using the review procedure.

## Blueprint

Three Markdown files in `final-blueprint`, at least 2,000 UTF-8 bytes each.

- **01-master-forensic-synthesis.md** unifies verified findings, extraction candidates and unresolved evidence.
- **02-master-architecture-spec-v1-0.md** begins with Decision Table immediately after the title. Include the exact required final headings in the arena configuration. Use one row per declared axis. Begin the first cell with its exact ID, e.g. `1. Correctness`. Escape pipes in cells. Every cell needs a concrete value.

| Axis | Mechanism | Source | Replaces | Evidence | Reversal test |
|---|---|---|---|---|---|
| 1. Correctness | Append-only edits | PRIOR R01 | Last writer wins | ASSERTED pending replay | Two accepted edits cannot both be recovered |

Use `PRIOR Rnn`, `HYBRID Rnn+Rmm` or `NEW` for provenance. Begin evidence with `TESTED` or `ASSERTED`. Never use MINE. Explain the chosen design. End with Build Plan, ordered packages, prerequisites, acceptance evidence and rollback. Leave no dependency on an unresolved decision.
- **03-council-adjudication-log.md** includes the sections below. Keep test results specific. Distinguish recommendations from confirmed decisions.

| Required heading | Contents |
|---|---|
| Scoring by Axis | Axis, Winner, Why, Evidence table with every axis once |
| Disputed Claims Resolved | ID, Test run, Result, Ruling table with every printed claim ID. Result starts with TESTED or UNTESTABLE. If empty write “No disputed claims were raised.” |
| Operator Decisions Applied | Each operator decision ID and its effect, or “No operator decisions on file.” |
| Open Questions for the Operator | Unresolved choices, default, consequences and reversal conditions |
| Panel | Requested and returned identities, reported effort, shared makers, conflicts, absences, rounds and each senior response. On the default roster add a separate Jester gallery with Grok’s actual words and symbolic vote, labelled weight zero. |
| Panel Input That Changed a Ruling | Change, originating seat, evidence rerun |
| Panel Input Rejected | Objection, reason, risk and disposition |

An optional `04-summary.html` introduces the final page. Use an offline HTML fragment with no scripts, external resources, head or body. Use text at least 18px and the theme variables `--cb-plane`, `--cb-surface`, `--cb-surface2`, `--cb-ink`, `--cb-ink2`, `--cb-line`, `--cb-accent`, `--cb-on-accent`, `--cb-note-bg` and `--cb-note-line`.

```powershell
python -B $gate render --final --arena $arena
python -B $gate verify --final --arena $arena
python -B $gate close --final --arena $arena
```

Stop on any failure. Return the local `04-master-human-blueprint.html` blueprint, decisions, evidence gaps, panel disposition and seal. The gate's local publication copies an offline file only. Do not post, commit or implement anything. Offer the separate pack operation only if available.
