# 0.4.0 · Architecture final ratification

The earlier three-round procedure could finish before the arbiter revised the specification. It also allowed a full-tier ruling to dispose of a material finding without a new vote. A reviewed draft could therefore differ from the delivered document.

Seven-seat architecture finals now bind the challenge to all three Markdown files and the optional summary. The gate replays the ballots, verifies the final files and checks the generated page against a fresh render. Even formatting edits require a new matching vote. This conservative rule avoids asking the editor to decide whether a change matters. The default architecture gate also checks its reviewed specification. Standalone review tiers, the three-seat panel, model selection and senior weights remain unchanged.

Seven-seat architecture runs use the review-council/2 receipt. The optional reading pack includes return opinions only with explicit permission.

Follow the [voting procedure](skills/nc3-delivery-review-council-skill/references/run.md#seven-seat-blueprint-vote). Only a preauthorized return can extend the three-round budget once. An expired budget, missing ballot, changed content, unresolved material finding or adverse result leaves the proposal unapproved. A verified collection alone grants no approval. Local receipts rely on accurate recording and isolation by the host. They do not establish provider execution.

## Upgrade and rollback

Start fresh runs with both matching skills. Keep older arenas with their original tools. Never convert an old receipt to claim a new approval. Use Python 3.12+ for the suite, or 3.11+ for the council pair. Verify the source and content pin independently. Rehearse with a disposable home, then obtain authorization before changing a real installation. Keep the same profile and home throughout. For suite and operator profiles retain verified local identity and private-term controls.

Use the old and new source installers as `$old` and `$new`. Set `$profile` to councils, suite or operator, `$target` to the explicit home and both pins to the verified profile digests. Check each exit and stop on drift, an existing retirement destination or a failed command.

```powershell
python -B $old --profile $profile --home $target --check
python -B $new --profile $profile --show-pin
# Confirm the installed old pin and proposed new pin before proceeding.
python -B $old --profile $profile --home $target --uninstall
python -B $new --profile $profile --home $target --pin $newPin
python -B $new --profile $profile --home $target --check
```

To roll back a verified new installation, retire it and restore the saved old pin. If the new install never started, confirm the destination is empty before restoring directly.

```powershell
python -B $new --profile $profile --home $target --uninstall
python -B $old --profile $profile --home $target --restore $oldPin
python -B $old --profile $profile --home $target --check
```

Keep retirement copies. The installer refuses to overwrite them. Reconcile partial installations before retrying. A runtime ZIP contains the inventory and payload. Use the verified source for the installer and offline tests listed in the README.
