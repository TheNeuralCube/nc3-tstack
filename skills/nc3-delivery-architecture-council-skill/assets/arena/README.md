# Architecture Council arena

This is an isolated working folder. Replace the example in brief.md and rubric.md. Edit council-arena.json before any round. Use the installed `nc3-delivery-architecture-council-skill` and its companion `nc3-delivery-review-council-skill`. The review skill judges sealed work.

When seven independent voters are required, set `question.seven_roster_sha256` to the lowercase SHA-256 of the approved roster file before any design. Follow the companion run procedure. Require at least two distinct design authors, a separate arbiter and seven other models. No Grok, no Jester and no prior baseline. Stop if any seat is missing.

1. Write the question, constraints, source permissions, tradeoffs and success criteria. Each axis has a unique alphanumeric or hyphenated ID and a name. The two heading lists describe the blind and final design. Keep Decision Table first in the final document. Set the minimum citation count to match permitted research.
2. The default uses only the brief. To authorize a read-only AUDIT_TARGET, add a top-level audit_target object with live (an absolute folder outside the arena), private_paths (excluded relative paths) and optionally snapshot (a new absolute folder outside both). Never read PRIVATE_PATHS. The gate never grants permission to read a source. Keep operator decisions in the separate table.
3. Start each challenger in a fresh session. Until lock-blind succeeds, do not open, list or extract `council-vault.zip`. Never edit a sealed file. Keep the question and inputs stable for all rounds. Use a new arena for a changed decision.
4. Request an independent arbiter only after all design rounds close. The full review uses three rounds and produces a local record under final-blueprint/panel. For seven voters, only an explicitly authorized return can add one vote on a changed blueprint. Use `--allow-return` at plan and init. Without approval of the exact final bytes, stop unapproved. Open the local HTML in human-reports when it closes.

The vault separates work during the protocol. It is not encrypted. Keep the entire arena private.
