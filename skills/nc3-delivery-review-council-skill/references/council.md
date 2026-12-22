# Default council

These rules apply only to the default profile. For seven independent voters use the [separate policy](run.md#seven-independent-voters) instead. Both profiles resolve families. Astra and Fable each count 1.5 only when both verified ballots explicitly choose the same option in that round. Otherwise each cast vote counts 1. A missing vote or abstention contributes zero. Only the default permits a Jester.

| Seat | Version floor | Role | Maximum advisory weight |
|---|---|---|---|
| GPT Astra | 6.3 | Senior | 1.5 |
| Claude Fable | 5.2 | Senior | 1.5 |
| Gemini Neon | 4 | Member | 1 |
| Claude Opus | 5.5 | Member | 1 |
| GPT Sol | 6.2 | Member | 1 |
| Grok | 4.7 | Court Jester | 0 |

Use only these six model families. The two seniors have equal standing. No other seat may be added by inference or to fill a gap.

## Always select the most recent available release

1. Refresh the orchestration catalog (in T3 use refresh=true before dispatch). Resolve any omitted family listings and stop if the relevant catalog is incomplete. Read the current orchestration catalog at the start of every run. Pass all models from the assigned providers to the roster command, including newly offered IDs. Keep only provider ID, availability flags, model IDs and supported option values. Never pass credentials or account details.
2. Run `python -B scripts/panel.py roster --capabilities <catalog.json>`. It orders numeric release parts within each named family and provider, so 6.10 follows 6.9. A newer release in the same family is authorized. Ignore previews, unversioned routers, dates, variants, other families and alternate providers. If a provider changes its naming scheme, flag the ambiguity before proceeding.
3. Use the selected IDs in the actual plan and confirm its authors, conflicts, availability, provider and effort. Name any missing seat. An unsupported effort on the newest model is a gap. Never fall back quietly to an older release or another model. Keep a run on its recorded models. An upgrade belongs to the next run.
4. `--require-all` requires the five voting members in each round. Without it the full tier needs four distinct voting models across three makers. A strict request never becomes a smaller panel. The Jester can be absent without affecting quorum. The three voting makers are OpenAI, Anthropic and Google. For a review of an existing change, excluding any of these makers prevents a full three-maker quorum. Explain the conflict. An architecture final instead applies its model-level author rules.

## How to weigh an answer

Gather replies independently and keep identities out of cross-examination. Read technical evidence before revealing roles. At adjudication, explicitly address Astra and Fable in turn. Apply the agreement rule afresh in each round. Match explicit vote labels exactly after trimming spaces. A verdict alone earns no bonus. Record their strongest points, the test that changed or upheld each position, and what entered the final design. When the seniors split, run the cheapest discriminating test and explain its outcome. Keep an unresolved material split visible. An independent arbiter writes the ruling. A vote total alone never decides it.

A model counts at most once toward quorum. Two models from one maker supply one source of independent corroboration. Discount a model's own work and agreement with an arbiter on that same model. Roles never change these limits. No vote authorizes an external action.

## The court Jester

Invite Grok in every full round when eligible and, if specifically requested, on the panel tier. Give the Jester the same permitted materials and no other answers. Ask for short, witty commentary on the question and one choice. Record the exact reply and show its vote, clearly uncounted, after the decision. Keep the gallery out of subsequent technical prompts. No vote weight, maker credit, quorum credit, veto, findings, closures, arbitration or tie-break. Never invent or paraphrase a missing reply.
