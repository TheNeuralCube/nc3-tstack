# NC3 Dev Stack

**Is there something to judge yet?** If you have a plan, change or competing options, start with Review Council. If you need several independent designs first, start with Architecture Council.

## Local suite candidate 0.4.0

[Release notes and reversible upgrade](RELEASE.md) · [Seven-seat blueprint vote](skills/nc3-delivery-review-council-skill/references/run.md#seven-seat-blueprint-vote)

An architecture approval covers the reviewed version. Seven-seat finals freeze the whole blueprint. Changed bytes require one authorized blind return to the original seven. Three-round limits still apply unless that return was authorized at setup.

Use Python 3.12+ and Git for the complete suite. The two councils alone support Python 3.11+. This branch adds nine local workflows. Their scripts read local inputs or produce rehearsal artifacts. The host and the operator retain responsibility for remote reads, writes and identity. No service is installed. Use the installer to select a profile. The ten historical entries have been replaced in this source tree. Their original versions remain in Git history.

| Task | Skill | Local result |
|---|---|---|
| Review comments | [Comments](skills/nc3-delivery-leaving-pr-comments-skill/SKILL.md) | Attribution, private terms and changed-line checks |
| Track a PR | [Monitoring](skills/nc3-delivery-babysit-pr-skill/SKILL.md) | Two-read readiness and duplicate wake detection |
| Prepare a PR | [Filing](skills/nc3-delivery-file-pr-skill/SKILL.md) | Verified destination, paths, commit range and draft digests |
| Refresh a change | [Modernization](skills/nc3-delivery-modernize-skill/SKILL.md) | Local evidence and detached merge or rebase rehearsal |
| Finish a change | [Delivery](skills/nc3-delivery-full-send-skill/SKILL.md) | Next proof or readiness state, never merge |
| Continue prior work | [Succession](skills/nc3-delivery-takeover-skill/SKILL.md) | Exclusive local claim, attribution and open issues |
| Resume | [Catch-up](skills/nc3-delivery-catch-up-skill/SKILL.md) | Evidence, disposition and settlement eligibility |
| Assess portability | [Portability](skills/nc3-delivery-hub-port-skill/SKILL.md) | Staged component pin or separately authorized checkout backup |
| Read closed reviews | [Council pack](skills/nc3-delivery-council-pack-skill/SKILL.md) | Operator-only local sources, change list and reading page |

### Exercise the suite

In a trusted source checkout run the tests below. Use a new disposable profile per package and put scratch outside the source. The export tests use local Git remotes and Windows junctions. Inventory and export default to offline. Only authorized remote reads may use an explicit --allow-remote NAME for each approved remote. A private path in the index, checked-out commit or bundled history stops the export.

```powershell
python -B tests/test_delivery.py -v
python -B scripts/select_skill.py "Monitor PR 12"
python -B scripts/install.py --profile suite --show-pin
python -B scripts/install.py --profile operator --show-pin
```

The default installer selects the pair. Specify the same profile on every command. The suite profile includes ten skills. The operator profile adds the reading packager. Use --package with a new path, verify the reported content digest against a trusted build and then use --pin with an explicit disposable --home. Verify with --check. To rehearse rollback use --uninstall to move verified copies to retirement and --restore PIN in that same profile. Different pins, extra files and unknown installations stop replacement. This does not automatically upgrade, retire or activate any existing commands.

### Preparing a profile

Start in a fresh, disposable home. The shared and operator profiles require a verified login and private terms. Use a host-approved identity record with a single login field. The installer checks equality and spelling. It cannot authenticate the record or verify the remote account. Never include credentials. Use an invented login only for local tests.

    python -B scripts/install.py --profile suite --home PROFILE --operator LOGIN --identity VERIFIED_JSON
    python -B scripts/install.py --profile suite --home PROFILE --inventory
    python -B scripts/install.py --profile suite --show-pin
    python -B scripts/install.py --profile suite --home PROFILE --pin VERIFIED_DIGEST
    python -B scripts/install.py --profile suite --home PROFILE --check

An identity change backs up the prior operator file once. Preserve that backup separately before another change. The installer creates a missing private-terms.txt and leaves existing terms alone. An empty file warns. Populate it privately before sharing. Configuration survives uninstall. The optional --skills list accepts comma-separated canonical folder names within the selected profile and includes dependencies. Keep that selection identical for the full lifecycle.

### Legacy rehearsal and recovery

Inventory reads catalogued entries in the selected home, including the legacy .agents location. Review every name, hash and dependency. Pending callers can block a partial replacement. Damaged copies receive no special exemption. The inventory digest binds all bytes, the profile path and selected skills. A managed installation must be checked and retired using its own matching profile and installer first. Never mix receipts.

Only when separately authorized, pass --retire-legacy DIGEST with the same explicit home and profile to move reviewed originals into the local legacy archive. Keep the full digest. Recheck the new install before activation. For recovery uninstall the verified new profile and use --restore-legacy DIGEST with the original selection. Existing destinations, drift, links or an incomplete manifest stop recovery. Restore an older managed package with its own installer. The Windows installer can shorten a directory name to fit but always validates the complete digest.

[Host observation protocol](tests/LOAD-RESULTS.md) describes evidence that still requires an isolated harness.

### PR observation contract

The owner collects two fresh records using the authorized host. The monitoring script reads a JSON array. Each record uses the following fields. Replace all fictional values, including both hashes, with observed facts. Use epoch seconds for observed. The second read must follow by at least ten seconds. A missing required check is pending until 30 minutes after the observed push. Unknown check protection is a hold. Use all current visible checks when no required checks are configured. Confirm policy none or no-plan and provide the complete workflows list in this case. Treat an omitted policy as unknown when required is empty. Add bindings keyed by check name for a required app_id or workflow_repo and workflow_path. Supply review_requests and review_digest for the two reads. A workflow without a run is pending for ten minutes. A truly empty, verified policy and empty inventory can pass without CI.

```json
{
  "repo": "example/orchard", "number": 12, "state": "OPEN", "observed": 100,
  "head": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "base": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "auto_merge": false, "queued": false, "draft": false, "unresolved": 0,
  "changes_requested": false, "merge_state": "CLEAN", "base_drift": false,
  "minutes_since_push": 8, "required": ["ci"],
  "checks": {"ci": {"head": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "state": "SUCCESS"}}
}
```

Use the latest review per reviewer. Include all unresolved threads. Compare overlapping base changes with the oldest relevant check start. Never represent missing data as false. Keep any earlier evidence after a restart. These are local evaluations of operator-supplied records. They cannot authenticate the remote observations. Inspect the live target again before any separately authorized external action.

## Local council candidate 0.4.0

This source candidate uses a new reply format. Use matching versions of both skills in a fresh profile and start new runs. Keep older runs with their original tools. Both councils ship together in each standard profile. Review older installations separately before activation.

**Seven independent voters requested?** Use the [explicit seven-voter procedure](skills/nc3-delivery-review-council-skill/references/run.md#seven-independent-voters) before creating an arena. It requires seven approved model families resolved to distinct IDs separate from the arbiter and authors, across at least three makers. No Jester or Grok participates. No seven-person roster ships here. Missing identities, capacity or authority stop the exercise. The default roster below cannot meet this request.

## Local council package

| Skill | Request | What the request allows | Outside the skill |
|---|---|---|---|
| [Architecture Council](skills/nc3-delivery-architecture-council-skill/SKILL.md) | “Architecture council” or an arena’s “final pass” | Create an isolated arena, seal blind designs, then request the full review | Changing the audited project, implementing the blueprint or publishing it |
| [Review Council](skills/nc3-delivery-review-council-skill/SKILL.md) | “Review loop”, “Sol loop”, “review council” or “full council” | Assess pinned work, record findings and issue a local recommendation | Writing designs for comparison, committing, pushing, filing, posting or merging |

The default package contains only the two councils. Existing skills with shorter names remain available until a separate cutover. For a reliable selection in a new Codex conversation, use the complete `$nc3-delivery-architecture-council-skill` or `$nc3-delivery-review-council-skill` name. In Claude Code use the same name with a leading slash. A quotation, status question, or prohibition grants no authority.

### Architecture Council

Ask for arena setup with the decision, permitted sources and constraints. Start a new folder and replace the sample brief and rubric before the first design. Give each challenger a fresh session, approve one blind round at a time and keep prior work sealed until that round locks. After comparison and closure, use an arbiter who did not author any design. Run two rounds of technical review, draft the blueprint, then have the council examine that draft in round three. Verify and seal the final Markdown, review records and offline page. The operator decides what to implement.

### Review Council

A loop selects one independent reviewer. A panel seats up to three makers. A full council uses the [operator roster and weighting rules](skills/nc3-delivery-review-council-skill/references/council.md). Its five voting seats are Astra and Fable as seniors and Neon, Opus and Sol as members. Grok supplies commentary and a symbolic vote with zero weight. Resolve the newest available release in each approved family at the start of a run. Keep the exact returned identities and input hashes. Astra and Fable each count 1.5 only when both verified ballots explicitly choose the same option in that round. Otherwise each cast vote counts 1. A missing vote or abstention contributes zero. A tie or a final lead of at most 0.5 requires an operator decision before full review approval. Each voter counts once for quorum. The arbiter reruns decisive checks and records a response to each senior opinion.

For a dry check, request just the roster and eligible seats. A full review needs four voting models from at least three makers. Use `--require-all` for all five. A review of an existing change bars author makers. If that removes a required maker the review stops. Architecture finals use model-level author restrictions. See the [run procedure](skills/nc3-delivery-review-council-skill/references/run.md) for inputs and commands. The local scripts never launch models. Real reviews require authorized orchestration.

## Local installation and verification

Use Python 3.12 or later for this sequence, including the cutover tests. The council pair alone supports Python 3.11. Reviewing a Git checkout also needs Git. Run the following in the source checkout. Use the pin from a verified package. Test a new package first with `--home` pointing to a disposable profile.

```powershell
python -B tests/check_repo.py --release
python -B tests/run_triggers.py --matrix
python -B tests/test_cutover.py
python -B tests/test_install.py
python -B tests/test_councils.py
python -B skills/nc3-delivery-review-council-skill/scripts/test_review.py
python -B skills/nc3-delivery-architecture-council-skill/scripts/test_council_gate.py
python -B scripts/install.py --package <new-zip-path>
python -B scripts/install.py --home <disposable-profile> --pin <verified-content-digest>
python -B scripts/install.py --home <disposable-profile> --check
```

The ZIP is a runtime inventory. Use the source checkout for the installer and compare its content pin with an independently verified package. Omission of `--home` selects the current user. The default profile writes only the pair into the Codex and Claude Code user skill directories. It records every file hash in `~/.nc3-tstack/installed.json`. An existing, changed or unrecognized copy stops installation. Verified repeated installs leave the files in place. `--uninstall` moves the verified pair and manifest into local retirement storage. It preserves other jobs. Restore an already retired pin before reusing it. A second retirement never overwrites the first copy. No task runs on a schedule. Remote releases, the wider cutover and retirement of old commands are separate decisions.

The optional Windows and Ubuntu workflow runs only on manual dispatch. Tests use generated documents, local temporary repositories and simulated replies. The route corpus tests local classification. Actual host activation requires separately captured event files. The release check requires the complete catalog, upstream mappings, runtime allowlists and dependency closure. It cannot certify live host behavior.

## Rules every rebuilt skill follows

- Use observed evidence. Separate facts from interpretation. Never infer acceptance from silence, a timeout, a clean rebase or an exhausted budget.
- Use the specified model families and efforts. Record the returned IDs. Weigh independence by model maker. Never invent votes or scores.
- Keep work scoped, use dedicated worktrees for authorized source changes, and clean up only identified resources. Decline unrelated edits.
- Ask for unsettled decisions. Check privacy and authorization before sharing anything. Keep the watcher with the owner of a PR.
- These councils never commit, push, post, merge, enable auto-merge, or join a merge queue. A technical approval carries no deployment authority.

## Source and dependencies

The local fork starts at `t3dotgg/tstack@1a1d7b0`. [Upstream intake](UPSTREAM.md) requires a Review Council assessment of the diff. Retain the original [MIT license](LICENSE). [The catalog](skills.toml) gives the complete dependency list. The offline installer resolves these dependencies for each selected job.

| Job | Required jobs |
|---|---|
| review-council | None |
| architecture-council | review-council |
| leaving-pr-comments | None |
| babysit-pr | leaving-pr-comments |
| file-pr | review-council, leaving-pr-comments, babysit-pr |
| modernize | leaving-pr-comments, babysit-pr |
| full-send | leaving-pr-comments, modernize, review-council, file-pr, babysit-pr |
| takeover | modernize, file-pr, babysit-pr, leaving-pr-comments |
| catch-up | modernize, leaving-pr-comments |
| hub-port | None |
| council-pack | leaving-pr-comments |
