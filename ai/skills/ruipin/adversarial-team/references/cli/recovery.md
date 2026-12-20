# CLI interruptions

Retry after an explicit database lock timeout. A lost reply can hide a committed write. Wait for the command to finish, inspect `todo --current` and use `history --mine` if needed. Repeat only if you confirm the write is missing. Escalate uncertainty to root.

On unexpected project changes or storage failure stop access and alert root. Report prior exposure or uncertainty to root. Root follows [session recovery](root-recovery.md). Never reuse an exposed or uncertain context for a restored initial pass. Discard outstanding requests, reread `todo --current` and pass `--epoch "$epoch"` **before** the command using the returned epoch on subsequent writes. Help reconstruct gaps with provenance and repeat uncertain work.
