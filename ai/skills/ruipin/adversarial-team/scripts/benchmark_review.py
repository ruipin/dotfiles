"""Compare CLI calls and response bytes in disposable sessions."""

import argparse
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from test_review import apply_delta, critique


def seed_report(call, count):
    """Submit one initial report and predict finding versions after publication and fixes."""
    call("root", "init", "--brief", "Prevent duplicate charges", "--constraints", "No network", "--check", "unit", "--mode", "build")
    call("root", "assign", "w", "--role", "writer", "--scope", "client.py", "--expected-version", 1)
    assignment = call("root", "assign", "r", "--role", "reviewer", "--scope", "client.py", "--expected-version", 2)
    citations = []
    expected_versions = {}
    for index in range(count):
        finding = call("r", "find", "--pass", assignment["pass"], *critique(evidence=f"Timeout on endpoint {index} repeated a charge"))
        citations.extend(["--critique", finding["event_id"]])
        # Every finding gets one publication and one fix. Each observation adds another version.
        expected_versions[finding["id"]] = finding["version"] + 2
    report = call("r", "report", "--pass", assignment["pass"], "--text", "All endpoints reproduced. GET untested. Guards needed.", *citations)
    return report, expected_versions


def measure_validation(script: Path, count: int, compact: bool) -> dict:
    """Count root calls and stdout from report inspection through validation with a warm cache."""
    sizes = []

    def call(actor, *args):
        """Record every successful response including its final newline."""
        command = [sys.executable, "-B", str(script), "--session", directory, "--as", actor, *map(str, args)]
        result = subprocess.run(command, capture_output=True, timeout=10, check=True)
        sizes.append(len(result.stdout))
        return json.loads(result.stdout)

    with tempfile.TemporaryDirectory() as directory:
        # Both paths start with the same complete findings from root's normal refresh.
        submitted, _ = seed_report(call, count)
        current = call("root", "todo", "--current")
        cache = {item["id"]: item for item in current["findings"]}
        sizes.clear()

        # Inspect every cited snapshot. A missing match must never look like a saving.
        options = ("--citations",) if compact else ()
        report = call("root", "show", submitted["id"], *options)
        inspected = set()
        for event_id in report["critique"]:
            if compact:
                match = report["unchanged_finds"][event_id]
                finding = cache[match["id"]]
                if match["version"] != finding["version"]:
                    raise AssertionError("stale cached finding")
            else:
                finding = call("root", "show", event_id)["record"]
            if finding["pass"] != report["pass"] or finding["actor"] != report["actor"] or not finding["evidence"]:
                raise AssertionError("missing or unrelated critique")
            inspected.add(finding["id"])
        if len(inspected) != count or inspected != set(cache):
            raise AssertionError("incomplete citation review")

        validated = call("root", "validate", report["id"], "--expected-version", report["version"])
        if validated["status"] != "VALIDATED":
            raise AssertionError("report validation failed")
        return dict(calls=len(sizes), total_bytes=sum(sizes))


def measure(script: Path, count: int, incremental: bool) -> dict:
    """Measure all three actors from C2 publication through a conflict, concurrent edit and stop."""
    sizes = Counter()
    actor_bytes = Counter()
    calls = 0

    def call(actor, *args, bucket="receipts", conflict=False):
        """Count actual stdout including line endings. A version conflict has only stderr."""
        nonlocal calls
        command = [sys.executable, "-B", str(script), "--session", directory, "--as", actor, *map(str, args)]
        result = subprocess.run(command, capture_output=True, timeout=10)
        calls += 1
        if conflict and result.returncode == 1 and b"version conflict" in result.stderr:
            return
        result.check_returncode()
        if conflict:
            raise AssertionError("stale write succeeded")
        sizes[bucket] += len(result.stdout)
        actor_bytes[actor] += len(result.stdout)
        return json.loads(result.stdout)

    with tempfile.TemporaryDirectory() as directory:
        # Seed the same review obligations in both versions. C1 setup is outside the measured window.
        report, expected_versions = seed_report(call, count)
        call("root", "validate", report["id"], "--expected-version", 1)
        writer = call("root", "switch", "w", "--expected-version", 4)
        draft = call("w", "submit", "--pass", writer["pass"], "--changes", "Guard POST", "--checks", "Timeout passed", "--uncertainties", "GET")
        call("root", "advance", "--submission", draft["id"], "--expected-version", 6)

        sizes.clear()
        actor_bytes.clear()
        calls = 0
        root, reviewer, writer = [call(actor, "todo", "--current", bucket="initial") for actor in ("root", "r", "w")]
        revision = writer["revision"]
        cache = {item["id"]: item for item in writer["findings"]}

        def refresh(*, stopped_revision=None):
            """Merge visible changes or reload the writer's view. STOP must force a full reload."""
            nonlocal revision
            if incremental:
                delta = call("w", "todo", "--since", revision, bucket="delta")
                if stopped_revision is not None and delta["refresh_required"] is not True:
                    raise AssertionError("STOP did not require a full refresh")
                if not delta["refresh_required"]:
                    apply_delta(cache, delta)
                    revision = delta["revision"]
                    return
            current = call("w", "todo", "--current", bucket="reload")
            if stopped_revision is not None:
                if (current["status"], current["project_access"], current["revision"]) != ("STOPPED", "none", stopped_revision):
                    raise AssertionError("writer reload missed STOP or disagreed with the poll")
            cache.clear()
            cache.update((item["id"], item) for item in current["findings"])
            revision = current["revision"]

        def check_cache():
            """Check finding IDs, versions and dispositions only. Routing can change without altering these."""
            versions = {key: item["version"] for key, item in cache.items()}
            if len(cache) != count or versions != expected_versions:
                raise AssertionError(f"expected {expected_versions}, cached {versions}")
            for key, item in cache.items():
                if item["id"] != key or item["status"] != "PENDING_VERIFICATION":
                    raise AssertionError(f"wrong finding or disposition for {key}")

        # Race the first fix, then change a different finding while the writer retries.
        ids = list(expected_versions)
        observations = {ids[0]: "Read timeout repeated the first charge"}
        if count > 1:
            observations[ids[-1]] = "Connection reset repeated the last charge"

        def observe(key):
            """Change the target version without changing the evidence visible in its record."""
            call("r", "observe", key, "--pass", reviewer["pass"], "--expected-version", cache[key]["version"],
                 *critique(evidence=observations[key]))
            expected_versions[key] += 1

        for index, key in enumerate(ids):
            # Count the baseline's initial read as its first pre-write reload.
            if not incremental and index:
                refresh()
            fix = ("fix", key, "--pass", writer["pass"], "--evidence", "Guarded POST. Timeout sends once.", "--expected-version")
            if index == 0:
                observe(key)
                call("w", *fix, cache[key]["version"], conflict=True)
                refresh()

            # The writer needs history to see the observation behind an unexpected version change.
            if key in observations:
                history = call("w", "history", key, bucket="detail")
                latest = history[-1]
                if (latest["command"], latest["finding_id"], latest["evidence"]) != ("observe", key, observations[key]):
                    raise AssertionError("missing observation evidence")
            if index == 0 and count > 1:
                observe(ids[-1])
            receipt = call("w", *fix, cache[key]["version"])
            if incremental:
                if receipt["previous_revision"] == revision:
                    cache[key] = receipt
                    revision = receipt["revision"]
                else:
                    refresh()

        # With no intervening write only the baseline should need its last fix.
        if call("w", "status", bucket="poll")["revision"] != revision:
            if incremental:
                raise AssertionError("writer revision fell behind before STOP")
            refresh()
        check_cache()

        # A routing change forces a fresh view and could hide a missed receipt or delta.
        call("root", "stop", "--expected-version", root["version"], "--reason", "End of exercise")
        stopped = call("w", "status", bucket="poll")
        if (stopped["status"], stopped["project_access"]) != ("STOPPED", "none"):
            raise AssertionError("writer poll missed STOP")
        if not stopped["revision"] or stopped["revision"] == revision:
            raise AssertionError("STOP did not change the writer revision")
        refresh(stopped_revision=stopped["revision"])
        check_cache()
    total = sum(sizes.values())
    if sum(actor_bytes.values()) != total:
        raise AssertionError("actor subtotals disagree with measured bytes")
    return dict(sizes, actor_bytes=actor_bytes, calls=calls, total_bytes=total)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--baseline", type=Path, help="directory containing the original review.py and its local imports")
    mode.add_argument("--validation", action="store_true", help="compare full and cached root report validation")
    args = parser.parse_args()
    script = Path(__file__).with_name("review.py")
    if args.validation:
        for size in (1, 10, 30):
            full = measure_validation(script, size, False)
            compact = measure_validation(script, size, True)
            print(json.dumps(dict(findings=size, full=full, compact=compact)))
    else:
        for size in (10, 30):
            before = measure(args.baseline / "review.py", size, False)
            after = measure(script, size, True)
            print(json.dumps(dict(findings=size, before=before, after=after)))
