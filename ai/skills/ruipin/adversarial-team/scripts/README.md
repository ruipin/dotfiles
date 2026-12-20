# Maintaining the review CLI

## Database compatibility

The SQLite schema and persisted JSON share one version. Increment `SCHEMA_VERSION` in [schema.py](schema.py) by one for any SQL schema change, new or changed record or event format, or incompatible change to the meaning of stored workflow state.

Give every stored record a fixed `Record` subclass and register its kind in `RECORD_TYPES`. Declare event details on `Event`. The shared `from_json()` and `to_json()` checks derive field names, types and optional keys from the dataclasses. Workflow code decides when optional details apply. Add round-trip and rejection tests when changing a model.

`init` stamps an empty database with SQLite's `PRAGMA user_version` in the same transaction that creates the tables and session. Every command checks this version before loading records. The CLI rejects unversioned legacy databases and older or newer versions, including backups. There are no migrations. Preserve the old directory and start a fresh session in a new one.

## Trust model

The CLI guards against mistakes by cooperating agents. It checks versions to catch stale updates, filters records to preserve independent assessments and enforces workflow transitions.

Each caller must configure `team_review` with the authorized absolute session directory and assigned actor, use the CLI exclusively for coordination records and respect project access rules. Anyone with database access can read hidden records or claim another actor with `--as`. The CLI cannot enforce filesystem permissions or verify reported evidence.

If cooperation is uncertain, choose manual coordination before dispatch. Never change modes mid-session. Enforce any required access restrictions separately.

## Architecture

[review.py](review.py) parses one command and prints its JSON result after commit. Keep `READ_COMMANDS` in sync with `add_read_commands()`. All other commands acquire the write lock before loading state.

[schema.py](schema.py) defines the JSON models and `ReviewStore`. The store owns database creation, connections, transactions and all SQL. `ReviewStore.open()` checks compatibility immediately after `BEGIN` and rolls back on failure. History is decoded as needed.

[workflow.py](workflow.py) implements the review rules in `Review`. For a missing item in `todo`, trace `read()` through `visible_records()` and `todo()`. For a rejected change, start at `write()` and follow `mutate()` to the command handler.

`Review.save()` calls `ReviewStore.save_record()` to replace the current snapshot in `records` and append an entry to `events` atomically. Observation evidence lives only in the event history.

## Testing

When editing these scripts, coordinate manually. You may run the scripts for isolated tests with disposable databases. Keep real sessions and their data out of tests. Run the suite from the skill directory containing `SKILL.md`.

```sh
python3 -B scripts/test_review.py -v
```

[test_review.py](test_review.py) creates a disposable database for each test and runs each CLI call in a separate process. To run one case, append its name, for example `ReviewTest.test_initial_isolation_after_merges`.

[benchmark_review.py](benchmark_review.py) compares two writer refresh policies for 10 and 30 findings. Use the same CLI on both sides to isolate the policy change.

```sh
python3 -B scripts/benchmark_review.py --baseline scripts
```

* `before` runs the CLI in the baseline directory. The writer reloads `todo --current` before each fix, counting the initial read as the first reload, and refreshes on conflicts and changed polls.
* `after` runs the local CLI. The writer applies matching receipts, requests `todo --since` on conflicts or missed changes and reloads `todo --current` when required.

Counts start with all three actors' initial C2 reads after publication and end with the writer's refresh after STOP. Calls include the rejected stale write. Bytes count JSON stdout including newlines, excluding stderr.

To compare code revisions as well, point `--baseline` at a compatible revision's scripts directory. Include `review.py` and all its local imports, currently `schema.py` and `workflow.py`.

Run `python3 -B scripts/benchmark_review.py --validation` separately to compare root's full event reads with `show REPORT_ID --citations` for 1, 10 and 30 unchanged FINDs. Counts include report inspection and validation. Both paths exclude setup and the initial `todo --current` that fills the cache.
