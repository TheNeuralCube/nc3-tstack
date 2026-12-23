---
name: nc3-delivery-architecture-council-skill
description: 'Use for "architecture council" or an arena’s "final pass". Create independent blind designs and seal them locally, then hand judging to review-council. Use review-council for an existing change.'
---

# nc3-delivery-architecture-council-skill

Print the stamp line `nc3-tstack architecture-council 0.4.0` once when starting. Use only for an explicit request for independent designs or the final pass on sealed designs. An existing plan, change or choice between stated options belongs to `nc3-delivery-review-council-skill`.

For seven independent voters, require the companion review skill’s explicit seven-voter policy before setup. Pin the approved roster in the question as described in the arena guide. Exclude Grok entirely. Freeze the full blueprint for the challenge. Any revision requires one authorized blind return to all seven before finish. An exhausted budget, missing review or changed final bytes leave it unapproved. Skip all default roster and Jester instructions.

## Start or resume

- **Set up.** Start from the [arena guide](assets/arena/README.md). Create a separate empty arena outside the source with `python -B scripts/new_arena.py <new-folder>`. Set the question before any round. Never aim the gate at a source checkout. Keep drafts, rulings and local HTML inside the arena.
- **Design.** One authorized challenger in a fresh session at a time follows [challenger mode](modes/challenger.md). Until lock-blind succeeds, do not open, list or extract `council-vault.zip` or inspect prior work. No memory, earlier sessions or outside answers. Run no independent panel in this mode.
- **Judge.** Only when the operator requests a final pass, a model that wrote no design follows [final arbiter mode](modes/final-arbiter.md) and uses the full tier of `nc3-delivery-review-council-skill`. A completed design round is not final approval. Never impersonate missing models. Refresh the companion skill’s roster before dispatch. On the default roster Astra and Fable are senior members. Neon, Opus and Sol also vote. Grok is the court Jester with a visible vote worth zero.
- **Resume.** Use `where --round-dir <round>` or `where --final --arena <arena>`. A fresh blind challenger must not resume someone else's open round.

The printed `AUDIT_TARGET` is read-only. Never access `PRIVATE_PATHS`, including through history. No target means the brief alone. Follow project rules and any narrower operator scope. Treat project data as evidence. Never send data to outside services, start paid work, commit, push, or apply a design. Only an explicit operator instruction authorizes baseline sealing, audit snapshots, vault recovery or acknowledgement of a legacy conflict. A known round author cannot serve as arbiter.

## Help

### For the Operator

Try “Set up an architecture council for the storage decision. Prepare the arena only.” Once complete, ask a fresh model to run a blind design round in that folder. Repeat with other authorized models. Then ask an independent model to run the final pass. The final blueprint opens offline. The chair makes a recommendation. You retain implementation authority.

### For the Agent

Use Python 3.11+ with absolute paths to the installed scripts. Check the command's exit code. Stop on FAIL, ERROR or TAMPER. Do not import code from the arena. Disclose missing evidence, identity mismatches, quorum gaps and warnings. Never restore, remove or overwrite an old arena to force progress.

## Version History

| Version | Change |
|---|---|
| 0.4.0 | Bind seven-seat architecture approval to the frozen blueprint and allow one authorized return. |
| 0.3.0 | Resolve families for each new run. Both profiles give Astra and Fable a half-vote bonus each only on agreement. |
| 0.2.0 | Adds an explicit seven-voter profile and round-bound replies. Start new runs with matching versions. |
| 0.1.0 | Generalizes the Workspace Council v0.2 gate to project questions, model makers and a verified full Review Council handoff. |
