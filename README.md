# nc3-tstack

**Is there something to judge yet?** If you have a plan, change or competing options, start with Review Council. If you need several independent designs first, start with Architecture Council.

## Local council candidate 0.3.0

This source candidate uses a new reply format. Use matching versions of both skills in a fresh profile and start new runs. Keep older runs with their original tools. Only use the packaged pair. Ten inherited skills in the source tree remain pending, including procedures that can authorize remote actions.

**Seven independent voters requested?** Use the [explicit seven-voter procedure](skills/nc3-delivery-review-council-skill/references/run.md#seven-independent-voters) before creating an arena. It requires seven approved model families resolved to distinct IDs separate from the arbiter and authors, across at least three makers. No Jester or Grok participates. No seven-person roster ships here. Missing identities, capacity or authority stop the exercise. The default roster below cannot meet this request.

## Local council package

| Skill | Request | What the request allows | Outside the skill |
|---|---|---|---|
| [Architecture Council](skills/nc3-delivery-architecture-council-skill/SKILL.md) | “Architecture council” or an arena’s “final pass” | Create an isolated arena, seal blind designs, then request the full review | Changing the audited project, implementing the blueprint or publishing it |
| [Review Council](skills/nc3-delivery-review-council-skill/SKILL.md) | “Review loop”, “Sol loop”, “review council” or “full council” | Assess pinned work, record findings and issue a local recommendation | Writing designs for comparison, committing, pushing, filing, posting or merging |

Only the two linked jobs ship in this local build. Existing skills with shorter names remain available until a separate cutover. For a reliable selection in a new Codex conversation, use the complete `$nc3-delivery-architecture-council-skill` or `$nc3-delivery-review-council-skill` name. In Claude Code use the same name with a leading slash. A quotation, status question, or prohibition grants no authority.

### Architecture Council

Ask for arena setup with the decision, permitted sources and constraints. Start a new folder and replace the sample brief and rubric before the first design. Give each challenger a fresh session, approve one blind round at a time and keep prior work sealed until that round locks. After comparison and closure, use an arbiter who did not author any design. Run two rounds of technical review, draft the blueprint, then have the council examine that draft in round three. Verify and seal the final Markdown, review records and offline page. The operator decides what to implement.

### Review Council

A loop selects one independent reviewer. A panel seats up to three makers. A full council uses the [operator roster and weighting rules](skills/nc3-delivery-review-council-skill/references/council.md). Its five voting seats are Astra and Fable as seniors and Neon, Opus and Sol as members. Grok supplies commentary and a symbolic vote with zero weight. Resolve the newest available release in each approved family at the start of a run. Keep the exact returned identities and input hashes. Astra and Fable each count 1.5 only when both verified ballots explicitly choose the same option in that round. Otherwise each cast vote counts 1. A missing vote or abstention contributes zero. A tie or a final lead of at most 0.5 requires an operator decision before full review approval. Each voter counts once for quorum. The arbiter reruns decisive checks and records a response to each senior opinion.

For a dry check, request just the roster and eligible seats. A full review needs four voting models from at least three makers. Use `--require-all` for all five. A review of an existing change bars author makers. If that removes a required maker the review stops. Architecture finals use model-level author restrictions. See the [run procedure](skills/nc3-delivery-review-council-skill/references/run.md) for inputs and commands. The local scripts never launch models. Real reviews require authorized orchestration.

## Local installation and verification

Use Python 3.11 or later. Reviewing a Git checkout also needs Git. Run the following in the source checkout. Use the pin from a verified package. Test a new package first with `--home` pointing to a disposable profile.

```powershell
python -B tests/check_repo.py
python -B tests/run_triggers.py
python -B tests/test_install.py
python -B tests/test_councils.py
python -B skills/nc3-delivery-review-council-skill/scripts/test_review.py
python -B skills/nc3-delivery-architecture-council-skill/scripts/test_council_gate.py
python -B scripts/install.py --package <new-zip-path>
python -B scripts/install.py --home <disposable-profile> --pin <verified-content-digest>
python -B scripts/install.py --home <disposable-profile> --check
```

The ZIP is a runtime inventory. Use the source checkout for the installer and compare its content pin with an independently verified package. Omission of `--home` selects the current user. The installer writes only the pair into the Codex and Claude Code user skill directories. It records every file hash in `~/.nc3-tstack/installed.json`. An existing, changed or unrecognized copy stops installation. Verified repeated installs leave the files in place. `--uninstall` moves the verified pair and manifest into local retirement storage. It preserves other jobs. No task runs on a schedule. Remote releases, the wider cutover and retirement of old commands are separate decisions.

The optional Windows and Ubuntu workflow runs only on manual dispatch. Tests use generated documents, local temporary repositories and simulated replies. The route corpus tests local classification. Actual host activation requires separately captured event files. The source check lists upstream jobs as pending. `--release` refuses a mixed catalog.

## Rules every rebuilt skill follows

- Use observed evidence. Separate facts from interpretation. Never infer acceptance from silence, a timeout, a clean rebase or an exhausted budget.
- Use the specified model families and efforts. Record the returned IDs. Weigh independence by model maker. Never invent votes or scores.
- Keep work scoped, use dedicated worktrees for authorized source changes, and clean up only identified resources. Decline unrelated edits.
- Ask for unsettled decisions. Check privacy and authorization before sharing anything. Keep the watcher with the owner of a PR.
- These councils never commit, push, post, merge, enable auto-merge, or join a merge queue. A technical approval carries no deployment authority.

## Source and dependencies

The local fork starts at `t3dotgg/tstack@1a1d7b0`. [Upstream intake](UPSTREAM.md) requires a Review Council assessment of the diff. Retain the original [MIT license](LICENSE). [The catalog](skills.toml) gives the complete dependency list. The table below groups jobs with identical dependencies.

| Job | Required jobs |
|---|---|
| Architecture Council | Review Council |
| Review Council | None |
| Upstream council, sol-loop, leaving-pr-comments | None |
| Upstream file-pr, babysit-pr, modernize, catch-up | leaving-pr-comments |
| Upstream full-send | sol-loop, file-pr, babysit-pr |
| Upstream full-stop | full-send |
| Upstream takeover | modernize, file-pr, babysit-pr, leaving-pr-comments |
