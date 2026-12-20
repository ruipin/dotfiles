#!/usr/bin/env python3
"""Local review CLI. Each invocation runs exactly one consistent read or atomic mutation."""

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # Reviewer invocations must leave the skill tree untouched.
from schema import ReviewStore
from workflow import ROOT, Review, require


# Keep in sync with add_read_commands. Every other command takes a write lock.
READ_COMMANDS = {"status", "todo", "show", "history", "preflight", "export"}
SEVERITIES = ("BLOCKER", "MAJOR", "MINOR", "NIT")


def nonempty(value: str) -> str:
    """Reject blank arguments while preserving whitespace in supplied text."""
    if not value.strip():
        raise argparse.ArgumentTypeError("expected non-empty text")
    return value


def session_directory(value: str) -> Path:
    """Reject paths that would select a different database after a working directory change."""
    directory = Path(nonempty(value))
    if not directory.is_absolute():
        raise argparse.ArgumentTypeError("expected an absolute path")
    return directory


class StoreOnce(argparse.Action):
    """Use for every single-value option. Leave defaults at None so the first value is distinguishable."""

    def __call__(self, parser, namespace, values, option_string=None):
        """Store the first value, rejecting duplicates even when the values agree."""
        if getattr(namespace, self.dest) is not None:
            parser.error(f"{option_string} may only be supplied once")
        setattr(namespace, self.dest, values)


def parse_arguments() -> dict:
    """Build the workflow request. argparse maps flag names like --expected-version to expected_version."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--session", action=StoreOnce, required=True, type=session_directory, help="absolute path to the authorized session directory")
    parser.add_argument("--as", action=StoreOnce, dest="actor", required=True, type=nonempty)
    parser.add_argument("--epoch", action=StoreOnce, help="token from todo after backup recovery")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, help_text, *required_fields, target=None, version=False, metavar=None):
        """Add a positional target and any required version and text flags."""
        subparser = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        if target:
            subparser.add_argument(target, type=nonempty, metavar=metavar)
        if version:
            subparser.add_argument("--expected-version", action=StoreOnce, required=True, type=int)
        for field in required_fields:
            subparser.add_argument("--" + field, action=StoreOnce, type=nonempty, required=True)
        return subparser

    add_read_commands(command)
    add_assignment_commands(command)
    add_review_commands(command)
    add_finding_commands(command)
    add_session_commands(command)
    args = parser.parse_args()
    if args.command == "assign" and args.parent is None:
        args.parent = ROOT
    return vars(args)


def add_read_commands(command):
    """Register queries here and in READ_COMMANDS so transact dispatches them to Review.read."""
    command("status", "poll access and the actor-visible revision returned by todo --current")
    todo = command("todo", "suggest actions and list waits and outstanding work")
    view = todo.add_mutually_exclusive_group()
    view.add_argument("--current", action="store_true", help="include pass inputs, latest reports, current submissions and resolved findings")
    view.add_argument(
        "--since", action=StoreOnce, type=nonempty, metavar="REVISION",
        help="changed and removed findings, or refresh_required for a new --current",
    )
    view.add_argument("--full", action="store_true", help="include all records visible to this actor")
    show = command(
        "show",
        "read a visible record by ID. Use REPORT_ID for report text and citations. "
        "Only root can inspect each cited EVENT_ID. Use history --mine for your events",
        target="id",
    )
    show.add_argument("--citations", action="store_true", help="root only, map unchanged FIND events in a report to cached finding IDs and versions")

    history = command("history", "trace a finding or list your events")
    selector = history.add_mutually_exclusive_group(required=True)
    selector.add_argument("id", nargs="?", type=nonempty, help="finding_id from a critique")
    selector.add_argument("--mine", action="store_true", help="list your events by command and pass for details beyond todo")

    command("preflight", "root only, list remaining closure gates")
    command("export", "root only, export session records and events")


def add_assignment_commands(command):
    """Register session setup, staffing and pass changes."""
    init = command("init", "start at C1 in REVIEW", "brief", "constraints")
    init.add_argument("--mode", action=StoreOnce, required=True, choices=["build", "review"])
    init.add_argument(
        "--low-effort", action="store_true",
        help="build only. Switch directly to a writer and assign reviewers in review phase after first publication",
    )
    init.add_argument("--check", action="append", required=True, type=nonempty)

    assign = command("assign", "create an assignment and first pass", "scope", target="name", version=True)
    assign.add_argument("--role", action=StoreOnce, required=True, choices=["writer", "reviewer"])
    assign.add_argument("--parent", action=StoreOnce, type=nonempty)
    assign.add_argument("--owner", action=StoreOnce, type=nonempty, help="writer responsible for this reviewer's findings")

    command("switch", "after all readers or the outgoing writer stop, grant one fresh WRITE pass", target="name", version=True)
    command("start", "start a new reviewer pass after validation", target="name", version=True)
    command(
        "release",
        "root only, end reviewer access after validation. Coverage lasts only for the current checkpoint. "
        "After advance, each released reviewer needs start NAME and a fresh validated pass even if another covers the same owner",
        target="name", version=True,
    )


def add_checkpoint_inputs(parser):
    """Offer the same optional replacement of constraints and required checks on advance and recover."""
    parser.add_argument("--constraints", action=StoreOnce, type=nonempty, help="replace shared constraints and keep assignment scopes. Requires --check")
    parser.add_argument("--check", action="append", type=nonempty, help="with --constraints, repeat for every required check")


def add_review_commands(command):
    """Register critique, report decisions and writer publication."""
    critique_fields = ("location", "evidence", "impact", "action", "check")
    find = command(
        "find",
        "reviewer creates a finding and returns event_id for report --critique. Root uses root-find",
        "pass", *critique_fields,
    )
    root_find = command(
        "root-find",
        "root only, open a finding using the session version. In WRITE select the active writer. "
        "Does not count as reviewer critique",
        *critique_fields, version=True,
    )
    root_find.add_argument("--owner", action=StoreOnce, type=nonempty, help="assigned writer required in build mode. Defaults to root in review mode")
    observe = command(
        "observe",
        "reviewers in review phase append critique to a finding. Initial reviewers use find. "
        "Returns event_id for report --critique and new observation.evidence and observation.pass "
        "alongside the original finding fields",
        "pass", *critique_fields, target="id", version=True,
    )
    for critique in (find, root_find, observe):
        critique.add_argument("--severity", action=StoreOnce, required=True, choices=SEVERITIES)

    report = command("report", "submit a pass for root validation. The returned id is the REPORT_ID for validate or reject", "pass")
    report.add_argument(
        "--critique", required=True, action="append", type=nonempty, metavar="EVENT_ID",
        help="cite every eligible find or observe event_id from the todo report action exactly once, "
             "in any order. If none remain after rejection, record fresh critique first",
    )
    report.add_argument("--text", action=StoreOnce, required=True, type=nonempty, help="summarize checks, gaps and outstanding work, even if none")
    command(
        "validate", "attest that the report meets the protocol. Use the report version for --expected-version",
        target="id", metavar="REPORT_ID", version=True,
    )
    reject = command(
        "reject",
        "retain the report and require a correction. Use the report version for --expected-version. "
        "For prose changes alone keep all critique",
        "reason", target="id", metavar="REPORT_ID", version=True,
    )
    reject.add_argument(
        "--invalid-critique", action="append", default=[], type=nonempty, metavar="EVENT_ID",
        help="repeat for each cited event to exclude from corrections. Resolve findings separately",
    )

    command("submit", "seal the integrated candidate and pause writing", "pass", "changes", "checks", "uncertainties")
    advance = command("advance", "publish the next checkpoint for REVIEW", version=True)
    advance.add_argument("--submission", action=StoreOnce, type=nonempty, help="sealed candidate ID, required in build mode only")
    add_checkpoint_inputs(advance)


def add_finding_commands(command):
    """Register versioned finding transitions and notice delivery."""
    command("fix", "record a fix on a published writer submission", "pass", "evidence", target="id", version=True)
    command(
        "defend", "owning writer moves an OPEN finding to DISPUTED in REVIEW or while active in WRITE",
        "pass", "evidence", target="id", version=True,
    )
    command(
        "verify",
        "reviewer in review phase moves PENDING_VERIFICATION or PENDING_RECHECK to VERIFIED. "
        "Report still requires separate find or observe critique",
        "pass", "evidence", target="id", version=True,
    )

    reopen = command(
        "reopen", "return to OPEN with evidence. Reviewers may reopen only pending verification, pending recheck or resolved findings",
        "evidence", target="id", version=True,
    )
    reopen.add_argument("--pass", action=StoreOnce, type=nonempty, help="required for reviewers, omit for root")

    accept = command("accept", "root in REVIEW may resolve OPEN, DISPUTED or PENDING_RECHECK with reasoning", "evidence", "reason", target="id", version=True)
    accept.add_argument("--session-version", action=StoreOnce, type=int, required=True)

    command("defer", "mark a finding DEFERRED. It remains unresolved. Only root can reopen it in REVIEW", "reason", target="id", version=True)
    command("block", "record unanimous missing information and require notice", "missing", "resume", target="id", version=True)
    command("deliver", "root only, confirm delivery of a due notice, including after STOP", "evidence", target="id", version=True)

    merge = command(
        "merge",
        "merge two findings with the same owner. The canonical finding resets to OPEN. "
        "Resolve cross-owner findings separately",
        "reason", target="id", version=True,
    )
    merge.add_argument("duplicate", type=nonempty)
    merge.add_argument("--other-version", action=StoreOnce, required=True, type=int)
    merge.add_argument("--severity", action=StoreOnce, required=True, choices=SEVERITIES)


def add_session_commands(command):
    """Register root's checks, recovery and closure commands."""
    command("check", "record a passing required check", "evidence", target="name", version=True)
    command(
        "invalidate-check", "root only in REVIEW, withdraw a passing check and clear final integration using the session version",
        "reason", target="name", version=True,
    )
    command("integrate", "attest final reconciliation after all other closure gates pass", "evidence", version=True)
    recover = command(
        "recover", "after unexpected changes or offline restore, reset review and require reconciliation",
        "reason", version=True,
    )
    add_checkpoint_inputs(recover)
    command("reconcile", "record recovery evidence and provenance", "evidence", version=True)
    stop = command("stop", "root only, halt and save the full session and outstanding findings", "reason", version=True)
    stop.add_argument(
        "--compact", action="store_true",
        help="return blockers and outstanding finding IDs, versions, owners and statuses without snapshots. "
             "Use todo --full if cached details are missing or stale",
    )
    command("close", "close if all gates pass", version=True)


def transact(directory: Path, request: dict):
    """Run one command against a consistent snapshot. Only root can create a session."""
    command = request["command"]
    if command == "init":
        require(request["actor"] == ROOT, "root required")

    writing = command not in READ_COMMANDS
    with ReviewStore.open(directory, command, writing=writing) as store:
        review = Review(store, request["actor"])
        if writing:
            return review.write(request)
        return review.read(**request)


def main() -> int:
    """Print JSON after commit. Report workflow and storage errors on stderr with exit code 1."""
    request = parse_arguments()
    directory = request.pop("session")
    try:
        result = transact(directory, request)
    except (OSError, ReviewStore.Error, ValueError) as error:
        print(f"review: {error}", file=sys.stderr)
        return 1

    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
