# One reviewer

Use `--tier loop`. “Sol loop” additionally sets `--sol`. Resolve Sol to the latest eligible version of that family before starting. If that exact seat is barred or unavailable, report the reason and stop. An ordinary loop selects the first eligible reviewer.

Fix known in-scope issues first when authorized. Send the intent, scope exclusions, local checks and one pinned diff. Keep stable finding IDs. Show changed code and unresolved items on recheck. The caller may rebut with evidence or make the smallest authorized fix. Decline out-of-scope items and incidental nits in writing. Prefer trimming code to adding machinery.

Do not regrade an open blocker or should. Only the originating reviewer or an explicit operator decision may close it. Record the operator's decision separately if necessary and leave the automated review unapproved. Stop on a current approval with no open blockers or shoulds. Stop as STUCK after two disputed replies or three total rounds across handoffs. For a known high-risk review set `--risk` to `security`, `permissions`, `auth`, `data-loss` or `concurrency` before starting. This allows up to five total rounds only while an evidenced blocker or should remains open. End after two disputed replies in either case. Never infer approval from silence.
