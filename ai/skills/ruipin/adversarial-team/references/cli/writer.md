# Writer CLI

`assignment_phase=write` persists while paused, even after `submit` and `advance`. Require explicit root authorization and `project_access=write` for project access.

`todo --current` and `--full` list check names in `required_checks`. Refresh after `advance` or `recover`.

```sh
# Stop all project access, including helpers, before submitting.
team_review submit --pass "$pass" \
    --changes "Guard POST" --checks "Timeout test passed" --uncertainties "GET untested"
```

Confirm the stop to root after sealing with `submit`. Only you and root see unpublished submission metadata. Publication shares the integrated submission across writers and reviewers in `review`.

For `defend ID` or `fix ID` use the cached `--pass`, finding `--expected-version` and fresh `--evidence`. On conflict refresh first. For each unexpected version change, read `history ID` and reassess before responding or retrying. `show ID` omits observation evidence.

Only when the receipt's `previous_revision` matches your cache, replace that finding and adopt `revision`. Otherwise the write succeeded amid other changes. Refresh with `todo --since` from your old revision to include them all. Never advance from a poll or an unrelated receipt.
