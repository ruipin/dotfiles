"""Exercise the public CLI from independent processes in disposable sessions."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing
from dataclasses import replace
from pathlib import Path
from textwrap import dedent
from unittest.mock import Mock, patch

from schema import Event, Record, ReviewStore

SCRIPT = Path(__file__).with_name("review.py")
PROCESS_TIMEOUT_SECONDS = 10
INTERRUPTED_AT_COMMIT = 79
# Structural fixture only. The CLI checks for nonblank prose, while root judges accuracy and completeness.
REPORT_SUMMARY = "Timeout reproduced. GET untested. POST guard outstanding."
REPORT = ("report", "--text", REPORT_SUMMARY)


def critique(severity="MAJOR", evidence="Timeout sent POST twice"):
    """Build a complete set of critique flags, varying only severity and evidence."""
    return (
        "--severity", severity, "--location", "client.py:42",
        "--evidence", evidence, "--impact", "Duplicate charge",
        "--action", "Restrict retries", "--check", "Assert one send",
    )


def apply_delta(cache, delta):
    """Update the benchmark's finding cache. A new duplicate can be merged before the next refresh."""
    for item in delta["changed"]:
        cache[item["id"]] = item
    for key in delta["removed"]:
        cache.pop(key, None)


class ReviewTest(unittest.TestCase):
    """Exercise a fresh database per test. Each CLI call runs in a separate process."""

    def setUp(self):
        """Keep the database and any backups in one disposable directory."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.session = Path(directory.name)
        self.database = self.session / "review.sqlite3"
        self.epoch = None

    def command(self, actor, *args):
        """Include the recovery epoch only after the test adopts it."""
        command = [sys.executable, "-B", str(SCRIPT), "--session", str(self.session), "--as", actor]
        if self.epoch:
            command.extend(["--epoch", self.epoch])
        command.extend(map(str, args))
        return command

    def call(self, actor, *args, expected_exit=0, env=None):
        """Return JSON on success or stderr on an expected workflow (1) or parser (2) error."""
        command = self.command(actor, *args)
        result = subprocess.run(command, capture_output=True, text=True, timeout=PROCESS_TIMEOUT_SECONDS, env=env)
        message = f"{actor} {args} returned {result.returncode}: {result.stdout} {result.stderr}"
        self.assertNotIn("Traceback", result.stderr, message)
        self.assertEqual(result.returncode, expected_exit, message)
        if expected_exit:
            self.assertFalse(result.stdout, message)
            self.assertTrue(result.stderr, message)
            return result.stderr
        return json.loads(result.stdout)

    def root(self, *args, **options):
        """Run a command as root with the same exit checks as participant calls."""
        return self.call("root", *args, **options)

    def session_change(self, *args, **options):
        """Use the latest session version. Tests for stale writes pass an explicit version to root()."""
        return self.root(*args, "--expected-version", self.root("todo")["version"], **options)

    def initialize(self, mode="build", *args, **options):
        """Create a session with one required unit check, defaulting to build mode."""
        return self.root("init", "--brief", "Prevent duplicate charges", "--constraints", "No network",
                         "--mode", mode, "--check", "unit", *args, **options)

    def assign(self, actor, role="reviewer", *args, scope="client.py", **options):
        """Assign a scope using the current session version."""
        return self.session_change("assign", actor, "--role", role, "--scope", scope, *args, **options)

    def begin_build(self):
        """Start with one writer and one reviewer still in the initial phase."""
        self.initialize()
        self.assign("W1", "writer")
        self.assign("R1")

    def begin_two_writer_build(self):
        """Assign one reviewer per writer. Both writers start paused."""
        self.initialize()
        self.assign("W1", "writer")
        self.assign("W2", "writer")
        self.assign("R1", "reviewer", "--owner", "W1")
        self.assign("R2", "reviewer", "--owner", "W2")

    def validate_initial_reviews(self):
        """Satisfy both owners' initial coverage requirements before a switch."""
        for actor in ("R1", "R2"):
            self.report_and_validate(self.find(actor), actor)

    def assert_active_writer(self, name):
        """Expect the named writer alone to be active, or pass None for no active writers."""
        assignments = self.root("todo")["assignments"]
        active = [assignment["actor"] for assignment in assignments if assignment["role"] == "writer" and assignment["active"]]
        self.assertEqual(active, [] if name is None else [name])

    def assignment(self, actor):
        """Read the actor's full assignment while they still have access to todo."""
        return self.call(actor, "todo", "--full")["assignment"]

    def on_pass(self, actor, *args, at=None, **options):
        """Default to the current assignment. Supply at for late work."""
        return self.call(actor, *args, "--pass", at or self.assignment(actor)["pass"], **options)

    def find(self, actor="R1", **options):
        """File the default critique on R1's pass unless the caller overrides actor or pass."""
        return self.on_pass(actor, "find", *critique(), **options)

    def report_and_validate(self, critique, actor="R1", at=None, summary=REPORT_SUMMARY, additional=()):
        """Cite the supplied critique events and return root's validation receipt."""
        citations = []
        for event in (critique, *additional):
            citations.extend(["--critique", event["event_id"]])
        report = self.on_pass(actor, "report", "--text", summary, *citations, at=at)
        self.assertEqual(report["status"], "SUBMITTED")
        validated = self.root("validate", report["id"], "--expected-version", report["version"])
        self.assertEqual(validated["status"], "VALIDATED")
        return validated

    def start(self, actor="R1", **options):
        """Start another pass for an existing reviewer using the version visible to root."""
        # Released reviewers need a restart before they can read their own assignment.
        assignments = self.root("todo")["assignments"]
        version = next(assignment["version"] for assignment in assignments if assignment["actor"] == actor)
        return self.root("start", actor, "--expected-version", version, **options)

    def release(self, actor="R1", **options):
        """Request release against the reviewer's current assignment version."""
        return self.root("release", actor, "--expected-version", self.assignment(actor)["version"], **options)

    def submit(self, actor="W1", changes="Guard POST", **options):
        """Seal a submission with sample checks and one explicit gap."""
        return self.on_pass(actor, "submit", "--changes", changes, "--checks", "Timeout test passed",
                            "--uncertainties", "GET untested", **options)

    def publish(self):
        """When eligible, switch to W1, submit the candidate and advance to REVIEW."""
        self.session_change("switch", "W1")
        draft = self.submit()
        return self.session_change("advance", "--submission", draft["id"])

    def accept(self, finding):
        """Combine the supplied finding version with the latest session version."""
        return self.root("accept", finding["id"], "--expected-version", finding["version"],
                         "--session-version", self.root("todo")["version"],
                         "--evidence", "Trace shows distinct requests", "--reason", "Separate checkout IDs")

    def record_check(self):
        """Supply passing evidence for the one check declared at initialization."""
        self.session_change("check", "unit", "--evidence", "20 tests passed")

    def integrate(self, **options):
        """Attempt final integration against the latest session version."""
        return self.session_change("integrate", "--evidence", "Reviewed final tree against brief and reconciled all findings", **options)



    # ------------------------------
    # Finding lifecycle and rechecks
    # ------------------------------

    def test_proposal_loop_and_recheck(self):
        """Carry an accepted finding through two publications and verify a separate fix at C3."""
        self.begin_build()
        initial = self.find()
        self.report_and_validate(initial)
        self.accept(initial)

        # At C2 the previous acceptance needs confirmation against the first publication.
        self.publish()
        self.accept(self.root("show", initial["id"]))

        finding = self.find()
        self.report_and_validate(finding)
        self.assertEqual(self.call("W1", "show", finding["id"])["status"], "OPEN")

        # Publish the second change. Even the finding accepted twice needs another decision at C3.
        old_pass = self.assignment("W1")["pass"]
        self.assertEqual(self.publish()["checkpoint"], "C3")
        self.assertEqual(self.root("show", initial["id"])["status"], "PENDING_RECHECK")
        self.accept(self.root("show", initial["id"]))

        # Publication bumped the open finding to version 2 and replaced the writer pass.
        fix = ("fix", finding["id"], "--expected-version", 2, "--evidence", "POST guard, timeout test passed")
        self.assertIn("use the current pass", self.on_pass("W1", *fix, at=old_pass, expected_exit=1))
        self.assertEqual(self.on_pass("W1", *fix)["status"], "PENDING_VERIFICATION")
        todo = self.call("R1", "todo")
        statuses = {item["id"]: item["status"] for item in todo["findings"]}
        self.assertEqual(statuses[finding["id"]], "PENDING_VERIFICATION")
        for command in ("verify", "reopen"):
            self.assertIn({"command": command, "id": finding["id"], "expected_version": 3, "pass": todo["pass"]}, todo["actions"])

        # Verification moves version 3 to 4. The same POST guard trades automatic recovery for safety.
        verify = self.on_pass("R1", "verify", finding["id"], "--expected-version", 3, "--evidence", "One POST, GET retries")
        self.assertEqual(verify["status"], "VERIFIED")
        tradeoff = "POST timeout leaves the charge outcome unknown"
        observation = self.on_pass(
            "R1", "observe", finding["id"], "--expected-version", 4, "--severity", "NIT", "--location", finding["location"],
            "--evidence", tradeoff, "--impact", "Caller must reconcile the charge manually",
            "--action", "Retain the single send", "--check", "Confirm timeout reaches the caller",
        )
        self.assertEqual(observation["status"], "VERIFIED")
        self.assertEqual(observation["evidence"], finding["evidence"])
        self.assertEqual(observation["pass"], finding["pass"])
        fresh = observation["observation"]
        self.assertEqual(fresh["evidence"], tradeoff)
        self.assertEqual(fresh["pass"], todo["pass"])
        self.assertNotEqual(fresh["pass"], finding["pass"])
        self.assertEqual(fresh["event_id"], observation["event_id"])

        # Missing GET coverage is independently actionable. Cite both events in the same report.
        gap = self.on_pass(
            "R1", "find", "--severity", "NIT", "--location", "test_client.py",
            "--evidence", "No GET timeout regression test", "--impact", "GET retries could silently disappear",
            "--action", "Add a GET timeout test", "--check", "Assert a retry after the first GET times out",
        )
        self.assertNotEqual(gap["id"], finding["id"])
        summary = "One POST on timeout requires manual reconciliation. GET retries confirmed. GET regression test still missing."
        validated = self.report_and_validate(observation, summary=summary, additional=(gap,))
        self.assertCountEqual(validated["critique"], [observation["event_id"], gap["event_id"]])

        history = self.call("R1", "history", finding["id"])
        authored = self.call("R1", "history", "--mine")
        self.assertIn(verify["event_id"], [event["event_id"] for event in authored])

        # The full record preserves the original critique. Only the event carries the later observation.
        events = {event["event_id"]: event for event in history}
        self.assertEqual(events[observation["event_id"]]["evidence"], fresh["evidence"])
        self.assertNotIn(fresh["evidence"], str(self.call("R1", "todo", "--full")["findings"]))

        self.record_check()

        # Release clears the reviewer gate, but the separate nit still requires a decision.
        self.assertIn("active reviewer R1", self.integrate(expected_exit=1))
        self.assertFalse(self.root("preflight")["ready"])
        self.release()
        self.assertIn(f"OPEN {gap['id']}", self.integrate(expected_exit=1))
        self.root("accept", gap["id"], "--expected-version", gap["version"], "--session-version", self.root("todo")["version"],
                  "--evidence", "GET retried on timeout in the manual check", "--reason", "Manual coverage suffices for this POST-only change")
        self.integrate()
        self.assertTrue(self.root("preflight")["ready"])
        self.session_change("close")

    def test_writer_waits_for_publication_before_fixing(self):
        self.begin_build()
        finding = self.find()
        todo = self.call("W1", "todo")
        self.assertEqual({action["command"] for action in todo["actions"]}, {"defend"})
        self.assertTrue(any(finding["id"] in wait for wait in todo["waiting_for"]))
        self.assertFalse(todo["closure_blockers"])

        fix = ("fix", finding["id"], "--evidence", "Added guard")
        self.assertIn("publish", self.on_pass("W1", *fix, "--expected-version", 1, expected_exit=1))

        # Publication refreshes the version. The paused writer may now record a fix without project access.
        self.report_and_validate(finding)
        self.publish()
        current = self.call("W1", "todo")
        self.assertFalse(current["active"])
        self.assertEqual(current["project_access"], "none")
        self.assertIn({"command": "fix", "id": finding["id"], "expected_version": 2, "pass": current["pass"]}, current["actions"])
        self.assertIn("version conflict", self.on_pass("W1", *fix, "--expected-version", 1, expected_exit=1))
        self.assertEqual(self.on_pass("W1", *fix, "--expected-version", 2)["status"], "PENDING_VERIFICATION")

    def test_root_find_in_review_invalidates_integration_without_adding_coverage(self):
        """Root's finding cannot replace reviewer critique. A late one invalidates readiness and queued writes."""
        self.initialize("review")
        args = ("root-find", *critique())
        self.assertIn("root owns", self.session_change(*args, "--owner", "W1", expected_exit=1))
        finding = self.session_change(*args)
        self.assertEqual((finding["owner"], finding["actor"], finding["checkpoint"], finding["status"]), ("root", "root", "C1", "OPEN"))
        self.assertNotIn("pass", finding)
        self.assertIn("assign reviewer for root", self.root("preflight")["problems"])
        self.assign("R1")
        self.assertIn("fresh critique", self.on_pass("R1", *REPORT, "--critique", finding["event_id"], expected_exit=1))
        other = self.find()
        self.report_and_validate(other)
        self.accept(other)
        self.accept(finding)
        self.release()
        self.record_check()
        self.integrate()
        self.assertTrue(self.root("preflight")["ready"])

        # A new root finding after integration invalidates both readiness and any queued session write.
        version = self.root("todo")["version"]
        late = self.root(*args, "--expected-version", version)
        todo = self.root("todo", "--full")
        self.assertIsNone(todo["integration"])
        self.assertEqual(todo["version"], version + 1)
        self.assertIn(f"OPEN {late['id']}", todo["closure_blockers"])
        before = self.root("export")
        self.assertIn("version conflict", self.root(*args, "--expected-version", version, expected_exit=1))
        self.assertEqual(self.root("export"), before)

    def test_root_find_requires_assigned_owner_and_active_writer_during_write(self):
        self.begin_two_writer_build()
        args = ("root-find", *critique())
        for owner in ((), ("--owner", "root"), ("--owner", "R1"), ("--owner", "missing")):
            self.assertIn("select an assigned writer", self.session_change(*args, *owner, expected_exit=1))
        target = (*args, "--owner", "W1")
        self.assertIn("root-find", self.root("find", "--pass", "root", *critique(), expected_exit=1))
        self.assertIn("root required", self.call("R1", *target, "--expected-version", 5, expected_exit=1))
        finding = self.session_change(*target)
        self.assertEqual(self.call("W1", "show", finding["id"])["owner"], "W1")

        # Compare hidden and nonexistent IDs to catch disclosure through different errors.
        for actor in ("R1", "W2"):
            error = self.call(actor, "show", finding["id"], expected_exit=1)
            self.assertEqual(error, self.call(actor, "show", "unknown", expected_exit=1))
            self.assertEqual(error, self.call(actor, "show", finding["event_id"], expected_exit=1))
            self.assertIn("record ID", error)
            self.assertIn("history --mine", error)
        self.validate_initial_reviews()
        self.session_change("switch", "W1")

        # Root can record a newly reported gap in WRITE, without taking project access.
        version = self.root("todo")["version"]
        self.assertIn("version conflict", self.root(*target, "--expected-version", version - 1, expected_exit=1))
        self.assertIn("active writer", self.session_change(*args, "--owner", "W2", expected_exit=1))
        gap = self.root(*target, "--expected-version", version)
        self.assertEqual(self.call("W1", "show", gap["id"])["owner"], "W1")
        self.call("W2", "show", gap["id"], expected_exit=1)
        self.root("block", gap["id"], "--expected-version", 1, "--missing", "Trace", "--resume", "Provide timeout trace")
        notice, = self.root("todo")["notices"]
        self.assertEqual(notice["finding"], gap["id"])
        self.root("deliver", notice["id"], "--expected-version", notice["version"], "--evidence", "User notified")
        self.assertEqual(self.root("todo")["project_access"], "none")
        self.assert_active_writer("W1")

        # A sealed candidate leaves no active owner until a fresh switch.
        self.submit()
        self.assertIn("active writer", self.session_change(*target, expected_exit=1))

    def test_session_requires_an_absolute_path_before_creation_or_read(self):
        """Contain regressions in a disposable working directory. Both commands must fail during parsing."""
        init = ("init", "--mode", "review", "--brief", "Retries", "--constraints", "Offline", "--check", "unit")
        for path in ("", "  ", "\t", ".", "relative/session"):
            for args in (init, ("todo",)):
                with self.subTest(path=path, command=args[0]):
                    command = self.command("root", *args)
                    command[command.index("--session") + 1] = path
                    result = subprocess.run(command, cwd=self.session, capture_output=True, text=True, timeout=PROCESS_TIMEOUT_SECONDS)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("--session", result.stderr)
                    self.assertIn("absolute path" if path.strip() else "non-empty text", result.stderr)
                    self.assertEqual(list(self.session.iterdir()), [])

    def test_session_path_requires_traversable_directories_before_parent_references(self):
        """An invalid child followed by .. must never route a read or a stop to its parent session."""
        self.initialize()
        status = self.root("status")
        (self.session / "file").touch()
        (self.session / "child").mkdir()
        before = self.database.read_bytes()

        # A real child directory allows a valid return to the session.
        with patch.object(self, "session", self.session / "child" / ".."):
            self.assertEqual(self.root("status"), status)

        stop = ("stop", "--reason", "Wrong session", "--expected-version", status["version"])
        for component in ("file", "missing"):
            with patch.object(self, "session", self.session / component / ".."):
                for args in (("status",), stop):
                    with self.subTest(component=component, command=args[0]):
                        self.assertIn("directory", self.root(*args, expected_exit=1))
                        self.assertEqual(self.database.read_bytes(), before)

    def test_duplicate_routing_options_fail_before_storage(self):
        """A second routing flag must fail during parsing, before either directory is touched."""
        init = ("init", "--mode", "review", "--brief", "Retries", "--constraints", "Offline", "--check", "unit", "--check", "lint")
        self.epoch = "first"
        for flag, value in (("--session", self.session / "other"), ("--as", "R1"), ("--epoch", "second")):
            for args in ((flag, value), (f"{flag}={value}",)):
                with self.subTest(args=args):
                    error = self.root(*args, *init, expected_exit=2)
                    self.assertIn(f"{flag} may only be supplied once", error)
                    self.assertEqual(list(self.session.iterdir()), [])

        # Repetition remains valid for command-specific lists.
        self.epoch = None
        self.assertEqual(self.root(*init)["checks"], {"unit": None, "lint": None})

    def test_duplicate_assignment_flags_fail_before_storage(self):
        """Protect assignment routing and root findings from repeated flags, even when values agree."""
        assign = ("assign", "R1", "--scope", "client.py", "--expected-version", 1)
        cases = (
            (assign, "--role", "reviewer", "writer"),
            ((*assign, "--role", "reviewer"), "--parent", "root", "R2"),
            ((*assign, "--role", "reviewer"), "--owner", "W1", "W2"),
            (("root-find", *critique(), "--expected-version", 1), "--owner", "W1", "W2"),
        )
        for command, flag, first, other in cases:
            for value in (first, other):
                for duplicate in ((flag, value), (f"{flag}={value}",)):
                    with self.subTest(command=command, duplicate=duplicate):
                        error = self.root(*command, flag, first, *duplicate, expected_exit=2)
                        self.assertIn(f"{flag} may only be supplied once", error)
                        self.assertFalse(self.database.exists())

        # A missing parent defaults to root. A single explicit parent must survive parsing.
        self.initialize()
        self.assertEqual(self.assign("W1", "writer")["parent"], "root")
        self.assertEqual(self.assign("W2", "writer", "--parent=W1")["parent"], "W1")

    def test_duplicate_selectors_and_single_values_fail_before_storage(self):
        """Only list options may collect multiple values. Reject duplicates before even init can write."""
        init = ("init", "--brief", "Retries", "--constraints", "Offline", "--check", "unit")
        advance = ("advance", "--expected-version", 1)
        cases = (
            (init, "--mode", "review", "build"),
            (advance, "--submission", "S1", "S2"),
            (("todo",), "--since", "old", "new"),
            (advance, "--constraints", "Offline", "Static"),
            (("check", "unit", "--expected-version", 1), "--evidence", "One", "Two"),
            (("report", "--pass", "P1", "--critique", "E1"), "--text", "First", "Second"),
            (("merge", "F1", "F2", "--expected-version", 1, "--other-version", 1, "--reason", "Same"), "--severity", "MAJOR", "NIT"),
        )
        for command, flag, first, other in cases:
            for duplicate in ((flag, other), (f"{flag}={first}",)):
                with self.subTest(command=command, duplicate=duplicate):
                    error = self.root(*command, flag, first, *duplicate, expected_exit=2)
                    self.assertIn(f"{flag} may only be supplied once", error)
                    self.assertFalse(self.database.exists())

    def test_duplicate_pass_and_version_guards_fail_before_storage(self):
        """Reject conflicting and identical guards before the CLI can try opening the absent database."""
        cases = (
            ("--pass", "find", *critique()),
            ("--pass", "reopen", "F1", "--evidence", "Regression", "--expected-version", 1),
            ("--expected-version", "close"),
            ("--session-version", "accept", "F1", "--expected-version", 1, "--evidence", "Trace", "--reason", "Separate requests"),
            ("--other-version", "merge", "F1", "F2", "--expected-version", 1, "--reason", "Same trace", "--severity", "MAJOR"),
        )
        for flag, *command in cases:
            for duplicate in ((flag, 2), (f"{flag}=1",)):
                with self.subTest(command=command, duplicate=duplicate):
                    error = self.root(*command, flag, 1, *duplicate, expected_exit=2)
                    self.assertIn(f"{flag} may only be supplied once", error)
                    self.assertFalse(self.database.exists())

    def test_unicode_survives_ascii_stdout_on_commit_and_reread(self):
        env = dict(os.environ, PYTHONIOENCODING="ascii")
        brief = "café → 東京 🧪"
        receipt = self.root("init", "--brief", brief, "--constraints", "No network", "--mode", "review", "--check", "unit", env=env)
        self.assertEqual(receipt["brief"], brief)
        self.assertEqual(self.root("todo", "--full", env=env)["brief"], brief)

    def test_command_help_explains_permissions_and_transitions(self):
        """Check workflow guidance in command help independently of the caller's terminal width."""
        cases = {
            "init": ("--low-effort", "build only", "Switch directly to a writer", "assign reviewers in review phase after first publication"),
            "preflight": ("root only",),
            "export": ("root only",),
            "defend": ("writer", "OPEN", "DISPUTED", "WRITE", "REVIEW"),
            "verify": ("reviewer", "PENDING_VERIFICATION", "PENDING_RECHECK", "VERIFIED", "separate find or observe"),
            "merge": ("same owner", "OPEN", "cross-owner"),
            "reject": ("--invalid-critique", "prose", "REPORT_ID", "EVENT_ID", "report version"),
            "validate": ("REPORT_ID", "report version"),
            "report": ("exactly once", "any order", "REPORT_ID", "EVENT_ID", "--text", "checks, gaps and outstanding work"),
            "status": ("revision", "todo --current"),
            "todo": ("suggest actions", "--current", "--full", "--since", "refresh_required"),
            "accept": ("root", "REVIEW", "OPEN", "DISPUTED", "PENDING_RECHECK"),
            "reopen": ("required for reviewers", "omit for root"),
            "defer": ("DEFERRED", "unresolved", "Only root can reopen it in REVIEW"),
            "root-find": ("active writer", "session version"),
            "deliver": ("root only", "STOP"),
            "release": ("root only", "access", "current checkpoint", "advance", "start", "validated pass", "same owner"),
            "stop": ("root only", "--compact", "outstanding", "todo --full"),
            "advance": ("--constraints", "--check", "repeat for every required check"),
            "recover": ("--constraints", "--check", "repeat for every required check"),
            "invalidate-check": ("root only", "REVIEW", "integration", "--reason", "--expected-version"),
            "show": ("history --mine", "REPORT_ID", "EVENT_ID"),
        }
        # Narrow terminals can split individual words and flags across lines.
        env = dict(os.environ, COLUMNS="80")
        for command, phrases in cases.items():
            with self.subTest(command=command):
                result = subprocess.run(self.command("root", command, "--help"), capture_output=True, text=True,
                                        check=True, timeout=PROCESS_TIMEOUT_SECONDS, env=env)
                for phrase in phrases:
                    self.assertIn(phrase, " ".join(result.stdout.split()))

    def test_single_failed_recheck_supplies_report_critique_on_the_same_id(self):
        """Reopening changes disposition. The observation at the new version supplies critique."""
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        self.accept(finding)
        self.publish()

        pending = self.root("show", finding["id"])
        self.assertEqual(pending["status"], "PENDING_RECHECK")
        reopened = self.on_pass("R1", "reopen", finding["id"], "--expected-version", pending["version"],
                                "--evidence", "Timeout still sent POST twice")
        error = self.on_pass("R1", *REPORT, "--critique", reopened["event_id"], expected_exit=1)
        self.assertIn("record fresh critique", error)

        # Cite only the observation. No unrelated finding is needed for a valid report.
        observation = self.on_pass("R1", "observe", finding["id"], "--expected-version", reopened["version"], *critique())
        report = self.report_and_validate(observation)
        self.assertEqual(report["critique"], [observation["event_id"]])
        only, = self.root("todo")["findings"]
        self.assertEqual((only["id"], only["status"]), (finding["id"], "OPEN"))

    def test_reviewers_cannot_override_root_dispositions_or_bypass_disputes(self):
        """Use direct commands even though the reviewer action menu omits these transitions."""
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        self.publish()
        key = finding["id"]
        disputed = self.on_pass("W1", "defend", key, "--expected-version", 2, "--evidence", "Separate requests")
        for status, version in [("DISPUTED", 3), ("DEFERRED", 4), ("BLOCKED", 5)]:
            if status == "DEFERRED":
                self.root("defer", key, "--expected-version", disputed["version"], "--reason", "Check trace")
            if status == "BLOCKED":
                self.root("block", key, "--expected-version", 4, "--missing", "Trace", "--resume", "Upload trace")
            error = self.on_pass("R1", "reopen", key, "--expected-version", version, "--evidence", "Retry failed", expected_exit=1)
            self.assertIn("only root", error)
            saved = self.root("show", key)
            self.assertEqual((saved["status"], saved["version"]), (status, version))
            if status != "DISPUTED":
                error = self.root("accept", key, "--expected-version", version, "--session-version", self.root("todo")["version"],
                                  "--reason", "Separate requests", "--evidence", "Trace", expected_exit=1)
                self.assertIn("OPEN, DISPUTED or PENDING_RECHECK", error)

        self.assertEqual(self.root("reopen", key, "--expected-version", 5, "--evidence", "Trace received")["status"], "OPEN")
        self.assertEqual(self.root("status")["due_notices"], 1)

    def test_dispute_failed_fix_and_reopening(self):
        """Reopen an accepted dispute and a failed fix on the same ID, then preserve its deferral across STOP."""
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)

        # Publication bumps the finding to version 2. Both readers should see the writer's dispute.
        self.publish()
        disputed = self.on_pass("W1", "defend", finding["id"], "--expected-version", 2, "--evidence", "Two checkout IDs")
        for actor in ("root", "R1"):
            findings = self.call(actor, "todo")["findings"]
            self.assertEqual([(item["id"], item["status"]) for item in findings], [(finding["id"], "DISPUTED")])

        accepted = self.accept(disputed)
        self.assertEqual(accepted["status"], "ACCEPTED")

        # Reopen the acceptance at version 4, then reopen the failed fix at version 6.
        reopen = ("reopen", finding["id"], "--evidence", "Read timeout still sent POST twice")
        self.on_pass("R1", *reopen, "--expected-version", 4)
        self.on_pass("W1", "fix", finding["id"], "--expected-version", 5, "--evidence", "Added guard")
        self.assertEqual(self.on_pass("R1", *reopen, "--expected-version", 6)["status"], "OPEN")

        # Stopping must preserve the deferred issue for follow-up.
        self.root("defer", finding["id"], "--expected-version", 7, "--reason", "Needs second trace")
        self.assertFalse(self.root("preflight")["ready"])
        self.session_change("stop", "--reason", "User boundary")
        records = self.root("export")["records"]
        stopped = next(record for record in records if record["kind"] == "session")
        self.assertEqual([(item["id"], item["status"]) for item in stopped["outstanding"]], [(finding["id"], "DEFERRED")])



    # ------------------------------
    # Review passes and visibility
    # ------------------------------

    def test_compact_todo_keeps_routing_and_full_todo_keeps_evidence(self):
        self.begin_build()
        finding = self.find()
        compact = self.call("R1", "todo")
        self.assertNotIn("assignment", compact)
        self.assertNotIn(finding["evidence"], str(compact))
        self.assertEqual(compact["findings"][0]["id"], finding["finding_id"])
        self.assertEqual(compact["pass"], finding["pass"])
        self.assertEqual(self.call("R1", "todo", "--full")["findings"][0]["evidence"], finding["evidence"])

        self.report_and_validate(finding)
        self.accept(finding)
        compact = self.root("todo")
        for field in ("findings", "reports", "passes"):
            self.assertFalse(compact[field])
        full = self.root("todo", "--full")
        self.assertEqual(full["findings"][0]["status"], "ACCEPTED")
        self.assertEqual(full["reports"][0]["status"], "VALIDATED")
        self.assertIn(finding["pass"], [work_pass["id"] for work_pass in full["passes"]])

    def test_current_view_inherits_matching_constraints_only(self):
        """Only current views inherit shared constraints. Released assignments retain their previous constraints."""
        constraints = "Use test fixtures"
        self.root("init", "--mode", "review", "--brief", "Check retries", "--constraints", constraints, "--check", "unit")
        for actor in ("R1", "R2", "R3"):
            self.assign(actor)
            self.report_and_validate(self.find(actor), actor)

        # Only --current removes repeated inputs. Polling and full records remain intact.
        for actor in ("root", "R1"):
            expected_actors = {"R1", "R2", "R3"} if actor == "root" else {"R1"}
            status = self.call(actor, "status")
            current = self.call(actor, "todo", "--current")
            self.assertEqual(current["constraints"], constraints)
            self.assertEqual(current["revision"], status["revision"])
            groups = [current["passes"]]
            if actor == "root":
                groups.append(current["assignments"])
            else:
                self.assertNotIn("assignment", current)
            for records in groups:
                self.assertCountEqual([record["actor"] for record in records], expected_actors)
                for record in records:
                    self.assertNotIn("constraints", record, record["id"])

            full = self.call(actor, "todo", "--full")
            self.assertEqual(full["constraints"], constraints)
            assignments = full["assignments"] if actor == "root" else [full["assignment"]]
            for records in (assignments, full["passes"]):
                self.assertCountEqual([record["actor"] for record in records], expected_actors)
                for record in records:
                    self.assertEqual(record["constraints"], constraints, record["id"])

        # A released assignment keeps its original inputs when the others advance.
        self.release("R3")
        self.session_change("advance", "--constraints", "Offline only", "--check", "unit")
        current = self.root("todo", "--current")
        self.assertEqual(current["constraints"], "Offline only")
        active = self.call("R1", "todo", "--current")
        self.assertEqual(active["constraints"], "Offline only")
        self.assertEqual(active["scope"], "client.py")
        released = next(item for item in current["assignments"] if item["actor"] == "R3")
        self.assertEqual(released["constraints"], constraints)

    def test_deltas_include_intervening_writes_and_merged_removals(self):
        """A successful mutation of A must not advance a cached revision past an unseen change to B."""
        self.begin_build()
        initial = self.call("R1", "todo", "--current")
        first = self.find()
        writer = self.call("W1", "todo", "--current")
        second = self.find()
        self.assertEqual(first["previous_revision"], initial["revision"])
        self.assertEqual(second["previous_revision"], first["revision"])
        self.assertEqual(second["revision"], self.call("R1", "status")["revision"])

        receipt = self.on_pass("W1", "defend", first["id"], "--expected-version", 1, "--evidence", "Private answer")
        self.assertNotEqual(receipt["previous_revision"], writer["revision"])
        delta = self.call("W1", "todo", "--since", writer["revision"])
        self.assertEqual(delta["revision"], receipt["revision"])
        self.assertEqual({item["id"] for item in delta["changed"]}, {first["id"], second["id"]})
        self.assertEqual(delta["revision"], self.call("W1", "status")["revision"])

        # Merge both records after the first refresh.
        self.root("merge", first["id"], second["id"], "--expected-version", 2, "--other-version", 1,
                  "--severity", "BLOCKER", "--reason", "Hidden merge")
        merged = self.call("W1", "todo", "--since", receipt["revision"])
        self.assertEqual(merged["removed"], [second["id"]])
        self.assertEqual(merged["changed"], self.call("W1", "todo", "--current")["findings"])

        # A slower writer never cached the duplicate. Removing it must still reconstruct the fresh view.
        cache = {item["id"]: item for item in writer["findings"]}
        self.assertNotIn(second["id"], cache)
        unseen = self.call("W1", "todo", "--since", writer["revision"])
        self.assertEqual(unseen["removed"], [second["id"]])
        apply_delta(cache, unseen)
        fresh = self.call("W1", "todo", "--current")
        self.assertEqual(list(cache.values()), fresh["findings"])
        self.assertEqual(unseen["revision"], fresh["revision"])

        # The initial reviewer must still see only their own historical snapshots.
        isolated = self.call("R1", "todo", "--since", first["revision"])
        self.assertEqual(isolated["revision"], second["revision"])
        self.assertFalse(isolated["removed"])
        only, = isolated["changed"]
        self.assertEqual((only["id"], only["version"], only["view"]), (second["id"], 1, "historical snapshot"))
        self.assertNotIn("Hidden merge", str(isolated))

    def test_delta_requires_same_actor_pass_and_access(self):
        """Isolate owner visibility first, then invalidate cursors as access, pass and recovery state change."""
        self.begin_two_writer_build()

        # Mixed-owner updates expose only W1's finding. A hidden update alone leaves its cursor unchanged.
        before = self.call("W1", "status")["revision"]
        finding = self.find()
        self.find("R2")
        only, = self.call("W1", "todo", "--since", before)["changed"]
        self.assertEqual(only["id"], finding["id"])
        writer = self.call("W1", "status")
        self.find("R2")
        self.assertEqual(self.call("W1", "todo", "--since", writer["revision"]),
                         dict(refresh_required=False, revision=writer["revision"], changed=[], removed=[]))
        for revision in ("unknown", finding["revision"], self.call("W2", "status")["revision"]):
            self.assertEqual(self.call("W1", "todo", "--since", revision), {"refresh_required": True})

        # Reporting ends read access even though the assignment keeps its pass.
        report = self.on_pass("R1", *REPORT, "--critique", finding["event_id"])
        self.assertEqual(report["revision"], self.call("R1", "status")["revision"])
        self.assertEqual(self.call("R1", "todo", "--since", finding["revision"]), {"refresh_required": True})
        self.root("validate", report["id"], "--expected-version", 1)
        validated = self.call("R1", "status")

        # Release allows history only. Restart and recovery both invalidate old cursors.
        self.release()
        for query in [("status",), ("todo", "--since", validated["revision"])]:
            self.assertIn("assignment ended", self.call("R1", *query, expected_exit=1))
        self.assertTrue(self.call("R1", "history", "--mine"))
        self.start()
        self.assertEqual(self.call("R1", "todo", "--since", validated["revision"]), {"refresh_required": True})
        self.session_change("recover", "--reason", "Offline restore", "--constraints", "Static checks only", "--check", "unit")
        self.assertEqual(self.call("W1", "todo", "--since", before), {"refresh_required": True})

    def test_current_groups_commands_for_each_actor_and_updates_them_on_fix(self):
        """Compare command hints with the existing menu before and after the writer responds."""
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        self.publish()
        writer = self.call("W1", "todo", "--current")
        reviewer = self.call("R1", "todo", "--current")
        self.assertEqual(writer["findings"][0]["commands"], ["defend", "fix"])
        self.assertNotIn("commands", reviewer["findings"][0])
        for flags in ((), ("--full",)):
            menu = self.call("W1", "todo", *flags)
            self.assertNotIn("commands", menu["findings"][0])
            self.assertEqual([action["command"] for action in menu["actions"]], ["defend", "fix"])

        # Fixing enables reviewer commands without changing the pass. Both reads must expose the same hints.
        self.on_pass("W1", "fix", finding["id"], "--expected-version", 2, "--evidence", "POST guarded")
        delta = self.call("R1", "todo", "--since", reviewer["revision"])
        self.assertEqual(delta["changed"], self.call("R1", "todo", "--current")["findings"])
        self.assertEqual(delta["changed"][0]["commands"], ["verify", "reopen"])

    def test_reopen_hints_for_resolved_findings_in_review(self):
        """Root and an unreported follow-up reviewer can reopen either resolution on the same checkpoint."""
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        self.publish()
        fixed = self.on_pass("W1", "fix", finding["id"], "--expected-version", 2, "--evidence", "Guarded POST")
        accepted = self.accept(self.session_change("root-find", "--owner", "W1", *critique()))

        # Observe the acceptance and verify the fix so both resolutions appear in the same delta.
        revisions = {actor: self.call(actor, "status")["revision"] for actor in ("root", "R1", "W1")}
        observed = self.on_pass("R1", "observe", accepted["id"], "--expected-version", accepted["version"], *critique("NIT"))
        verified = self.on_pass("R1", "verify", fixed["id"], "--expected-version", fixed["version"], "--evidence", "One POST")
        for actor, revision in revisions.items():
            with self.subTest(actor=actor):
                current = self.call(actor, "todo", "--current")
                delta = self.call(actor, "todo", "--since", revision)
                self.assertEqual(delta["changed"], current["findings"])
                commands = {item["status"]: item.get("commands", []) for item in current["findings"]}
                expected_commands = [] if actor == "W1" else ["reopen"]
                self.assertEqual(commands, {"ACCEPTED": expected_commands, "VERIFIED": expected_commands})

                # Compact todo omits resolved records but keeps the version and pass needed to act.
                menu = self.call(actor, "todo")
                self.assertFalse(menu["findings"])
                actions = [action for action in menu["actions"] if action["command"] == "reopen"]
                if actor == "W1":
                    self.assertFalse(actions)
                    continue
                scope = {"pass": current["pass"]} if actor == "R1" else {}
                expected = [dict(command="reopen", id=item["id"], expected_version=item["version"], **scope) for item in (observed, verified)]
                self.assertCountEqual(actions, expected)

        # Reporting freezes the reviewer. A new initial reviewer cannot see either finding.
        self.on_pass("R1", *REPORT, "--critique", observed["event_id"])
        self.assign("late")
        for actor in ("R1", "late"):
            for flags in ((), ("--current",)):
                menu = self.call(actor, "todo", *flags)
                self.assertNotIn("reopen", [action["command"] for action in menu["actions"]])
                if actor == "late":
                    self.assertFalse(menu["findings"])
                for item in menu["findings"]:
                    self.assertNotIn("reopen", item.get("commands", []))

    def test_current_indexes_recurrence_and_preserves_full_details(self):
        self.begin_build()
        finding = self.find()
        report = self.report_and_validate(finding)
        # Current views omit duplicated inputs and group finding commands beside their target.
        root = self.root("todo", "--current")
        self.assertNotIn("text", root["reports"][0])
        self.assertEqual(root["findings"][0]["commands"], ["block", "accept"])
        self.start()
        writer = self.call("W1", "todo", "--current")
        self.assertNotIn("assignment", writer)
        self.assertEqual(writer["scope"], "client.py")
        self.assertNotIn("defend", str(writer["actions"]))
        self.assertEqual(writer["findings"][0]["commands"], ["defend"])
        self.assertNotIn("problems", root)

        # Resolution replaces the full record with a recurrence summary and removes the writer command.
        accepted = self.accept(finding)
        delta = self.call("W1", "todo", "--since", writer["revision"])
        self.assertEqual(delta["changed"], self.call("W1", "todo", "--current")["findings"])
        entry, = delta["changed"]
        for key in ("id", "version", "severity", "status", "location", "impact", "action", "owner"):
            self.assertEqual(entry[key], accepted[key])
        self.assertNotIn("decision", entry)
        self.assertNotIn("commands", entry)

        # Full views and direct lookups retain the decision and original report prose.
        full, = self.call("W1", "todo", "--full")["findings"]
        self.assertEqual(full, self.call("W1", "show", accepted["id"]))
        self.assertEqual(full["decision"]["command"], "accept")
        self.assertEqual(self.root("show", report["id"])["text"], REPORT_SUMMARY)

    def test_rechecks_keep_one_decision_per_canonical_finding(self):
        """Review three dispositions after repeated resets without loading merged or observation history."""
        self.begin_build()
        initial = self.find()
        self.report_and_validate(initial)
        self.publish()

        # Merge a resolved duplicate. Its disposition must never become the canonical decision.
        first, second, third = (self.find() for _ in range(3))
        alias = self.accept(self.root("show", initial["id"]))
        canonical = self.root("merge", first["id"], alias["id"], "--expected-version", first["version"],
                              "--other-version", alias["version"], "--severity", "MAJOR", "--reason", "Same timeout")

        # Leave one fix pending, verify a second and accept the third with a rationale.
        fixed = self.on_pass("W1", "fix", first["id"], "--expected-version", canonical["version"], "--evidence", "Guarded POST")
        patch = self.on_pass("W1", "fix", second["id"], "--expected-version", second["version"], "--evidence", "Guarded GET")
        verified = self.on_pass("R1", "verify", second["id"], "--expected-version", patch["version"], "--evidence", "GET retries once")
        accepted = self.accept(third)
        expected = {item["id"]: item["decision"] for item in (fixed, verified, accepted)}
        self.report_and_validate(first, additional=(second, third))
        self.publish()

        # An observation between publications changes the version but leaves the basis for recheck intact.
        before = self.call("R1", "todo", "--current")["findings"]
        current = next(item for item in before if item["id"] == first["id"])
        marker = "Observation details " * 100
        observed = self.on_pass("R1", "observe", first["id"], "--expected-version", current["version"], *critique(evidence=marker))
        self.report_and_validate(observed)
        self.publish()
        self.assign("late")
        self.epoch = self.session_change("recover", "--reason", "Unexpected drift")["epoch"]
        self.session_change("reconcile", "--evidence", "Checked actual files")

        # Initial reviewers stay isolated. Full history still supplies additional context for R1.
        after = self.call("R1", "todo", "--current")["findings"]
        for findings in (before, after):
            self.assertEqual({item["status"] for item in findings}, {"PENDING_RECHECK"})
            self.assertEqual({item["id"]: item["decision"] for item in findings}, expected)
        # Allow one extra version digit per finding, with no accumulation of past decisions.
        self.assertLessEqual(len(json.dumps(after)), len(json.dumps(before)) + len(before))
        self.assertNotIn(marker, str(after))
        self.assertIn(marker, str(self.call("R1", "history", first["id"])))
        self.assertFalse(self.call("late", "todo", "--current")["findings"])

    def test_status_tracks_visible_writes_without_disclosing_other_owners(self):
        """Track who sees status changes as a reviewer files a finding, the writer disputes it and the reviewer reports."""
        self.begin_two_writer_build()
        initial = self.root("todo", "--current")
        writer = self.call("W1", "status")
        hidden = {actor: self.call(actor, "status") for actor in ("R2", "W2")}
        self.assertEqual(initial["revision"], self.root("status")["revision"])
        # Cursors derive from visible records. No actor's cursor belongs in persistent history.
        self.assertNotIn('"revision":', json.dumps(self.root("export")))

        # A reviewer write changes only the finding, leaving the session version
        # unchanged. Only the reviewer, root and the owner should see the change.
        finding = self.find()
        current = self.root("todo", "--current")
        self.assertEqual(current["version"], initial["version"])
        self.assertNotEqual(current["revision"], initial["revision"])
        self.assertEqual(current["revision"], self.root("status")["revision"])
        updated = self.call("W1", "status")
        self.assertNotEqual(updated["revision"], writer["revision"])
        self.assertEqual(writer["unresolved_findings"], 0)
        self.assertEqual(updated["unresolved_findings"], 1)
        self.assertNotIn("due_notices", writer)
        self.assertNotIn("pending_reports", writer)
        self.assertEqual(hidden, {actor: self.call(actor, "status") for actor in hidden})

        # A writer decision changes the same record. Even a revision change
        # would disclose the response to an isolated reviewer.
        isolated = self.call("R1", "status")
        self.assertNotIn("unresolved_findings", isolated)
        self.on_pass("W1", "defend", finding["id"], "--expected-version", 1, "--evidence", "Private trace")
        self.assertNotEqual(self.root("status")["revision"], current["revision"])
        self.assertEqual(self.call("R1", "status"), isolated)
        self.assertEqual(self.call("R1", "todo", "--current")["revision"], isolated["revision"])

        # Pending reports are visible to root but private from the writer.
        writer = self.call("W1", "status")
        root = self.root("status")
        self.on_pass("R1", *REPORT, "--critique", finding["event_id"])
        submitted = self.root("status")
        self.assertNotEqual(submitted["revision"], root["revision"])
        self.assertEqual(root["pending_reports"], 0)
        self.assertEqual(submitted["pending_reports"], 1)
        self.assertEqual(self.call("W1", "status"), writer)

    def test_root_status_distinguishes_session_version_from_visible_revision(self):
        """A non-session receipt can leave root needing a version. A participant write can also invalidate the cache."""
        self.begin_build()
        cached = self.root("todo", "--current")
        for actor in ("R1", "W1"):
            self.assertNotIn("version", self.call(actor, "status"))

        # A participant changes the revision without consuming the session version.
        self.find()
        before_assignment = self.root("status")
        self.assertEqual(before_assignment["version"], cached["version"])
        self.assertNotEqual(before_assignment["revision"], cached["revision"])
        refreshed = self.root("todo", "--current")
        self.assertEqual(before_assignment["revision"], refreshed["revision"])

        # An assignment receipt returns the assignment's version. Poll for the next session write.
        receipt = self.root("assign", "R2", "--role", "reviewer", "--scope", "client.py", "--expected-version", refreshed["version"])
        poll = self.root("status")
        self.assertEqual(receipt["previous_revision"], refreshed["revision"])
        self.assertEqual(receipt["revision"], poll["revision"])
        self.assertNotEqual(receipt["version"], poll["version"])
        self.assertEqual(poll["version"], self.root("todo")["version"])
        check = ("check", "unit", "--evidence", "Tests passed", "--expected-version")
        self.assertIn("version conflict", self.root(*check, before_assignment["version"], expected_exit=1))
        saved = self.root(*check, poll["version"])
        self.assertEqual(saved["previous_revision"], poll["revision"])

    def test_current_view_and_status_stay_small_across_review_passes(self):
        self.initialize("review")
        self.assign("R1")
        finding = self.find()
        self.report_and_validate(finding)
        accepted = self.accept(finding)
        self.start()
        self.root("todo", "--current", "--full", expected_exit=2)

        # Repeat one observation to grow history without growing the live issue set.
        # Compare equally fresh passes so changes in required work cannot mask growth.
        before = self.call("R1", "todo", "--current")
        status = self.call("R1", "status")
        self.assertEqual(status["unresolved_findings"], 0)
        version = accepted["version"]
        for _ in range(3):
            observation = self.on_pass("R1", "observe", finding["id"], "--expected-version", version, *critique("NIT"))
            version = observation["version"]
            self.report_and_validate(observation)
            self.start()

        current = self.call("R1", "todo", "--current")
        # Allow small differences in version counters. Even one stale pass
        # would exceed this allowance.
        self.assertLessEqual(len(json.dumps(current)), len(json.dumps(before)) + 32)
        self.assertLessEqual(len(json.dumps(self.call("R1", "status"))), len(json.dumps(status)) + 32)
        self.assertLess(len(json.dumps(status)), 512)
        self.assertEqual(len(current["passes"]), 1)
        self.assertFalse(current["reports"])
        self.assertEqual(current["findings"][0]["status"], "ACCEPTED")
        self.assertEqual(current["findings"][0]["version"], version)
        self.assertEqual(len(self.call("R1", "todo", "--full")["reports"]), 4)
        self.assertFalse(self.root("todo", "--current")["reports"])

    def test_status_counts_live_findings_without_listing_them(self):
        self.begin_build()
        self.report_and_validate(self.find())
        self.start()
        self.assertEqual(self.root("status")["pending_reports"], 0)
        actors = ("root", "W1", "R1")
        before = {actor: self.call(actor, "status") for actor in actors}

        # Cross a decimal boundary. Only the extra count digit should add size.
        for _ in range(9):
            self.find()
        for actor in actors:
            after = self.call(actor, "status")
            self.assertEqual(before[actor]["unresolved_findings"], 1)
            self.assertEqual(after["unresolved_findings"], 10)
            self.assertLessEqual(len(json.dumps(after)), len(json.dumps(before[actor])) + 1)

    def test_initial_isolation_after_merges(self):
        """A late reviewer sees only their own original critique until a new pass reveals the publication."""
        self.begin_build()
        marker = "HIDDEN_WRITER_CONTENT"
        self.report_and_validate(self.find())
        self.session_change("switch", "W1")
        submission = self.submit(changes=marker)
        self.session_change("advance", "--submission", submission["id"])

        # A newly assigned reviewer remains isolated even though an integrated draft already exists.
        self.assign("late")
        finding = self.find("late")
        duplicate = self.find("late")
        self.on_pass("W1", "defend", finding["id"], "--expected-version", 1, "--evidence", marker)
        merged = self.root("merge", finding["id"], duplicate["id"], "--expected-version", 2, "--other-version", 1,
                           "--severity", "BLOCKER", "--reason", marker)
        self.assertEqual(merged["status"], "OPEN")
        self.assertEqual(self.root("show", duplicate["id"])["status"], "MERGED")

        self.assertEqual(self.root("show", submission["event_id"])["record"]["changes"], marker)
        # Scan the entire reply. A hidden value anywhere, even in nested history, is a leak.
        visible_queries = (
            ("todo",), ("todo", "--current"), ("todo", "--full"),
            ("history", "--mine"), ("history", finding["id"]), ("show", finding["id"]),
        )
        for args in visible_queries:
            result = str(self.call("late", *args))
            for hidden in [marker, "BLOCKER", "DISPUTED", submission["id"]]:
                self.assertNotIn(hidden, result)
        hidden_queries = (
            ("show", submission["id"]), ("show", submission["event_id"]),
            ("history", submission["id"]), ("export",),
        )
        for args in hidden_queries:
            self.assertNotIn(marker, self.call("late", *args, expected_exit=1))

        # Only a fresh pass after validation may see the publication.
        report = self.on_pass("late", *REPORT, "--critique", finding["event_id"], "--critique", duplicate["event_id"])
        self.root("validate", report["id"], "--expected-version", report["version"])
        self.assertNotIn(marker, str(self.call("late", "todo", "--full")))
        self.start("late")
        self.assertEqual(self.call("late", "show", submission["id"])["changes"], marker)

    def test_root_can_match_cached_finds_without_changing_report_or_validation(self):
        """Only root gets citation hints. Ordinary report and event reads still supply full detail."""
        self.begin_build()
        finding = self.find()
        event_id = finding["event_id"]
        report = self.on_pass("R1", *REPORT, "--critique", event_id)
        show = ("show", report["id"], "--citations")
        for actor in ("R1", "W1"):
            self.assertIn("root required", self.call(actor, *show, expected_exit=1))
        self.root("show", finding["id"], "--citations", expected_exit=1)

        # Match the complete cached snapshot to the same event a cache miss would require.
        original = self.root("show", report["id"])
        cached, = self.root("todo", "--current")["findings"]
        match = {event_id: dict(id=cached["id"], version=cached["version"])}
        self.assertEqual(self.root(*show), dict(original, unchanged_finds=match))
        self.assertEqual(self.root("show", report["id"]), original)
        event = self.root("show", event_id)
        self.assertEqual((event["actor"], event["pass"]), (report["actor"], report["pass"]))
        self.assertEqual(event["record"], self.root("show", cached["id"]))
        self.assertEqual(event["record"]["evidence"], cached["evidence"])

        # Even a prose-only rejection requires full review of the corrected report.
        self.root("reject", report["id"], "--expected-version", report["version"], "--reason", "Clarify tests")
        correction = self.on_pass("R1", "report", "--text", "Timeout failed. No gaps. Fix POST.", "--critique", event_id)
        self.assertEqual(self.root("show", correction["id"], "--citations")["unchanged_finds"], {})
        self.assertEqual(self.root("show", event_id), event)
        self.root("validate", correction["id"], "--expected-version", correction["version"])

    def test_citation_hints_exclude_observations_and_changed_finds(self):
        """One report mixes an unchanged finding with two events needing full inspection."""
        self.begin_build()
        self.report_and_validate(self.find())
        self.start()
        changed = self.find()
        stable = self.find()
        observation = self.on_pass("R1", "observe", changed["id"], "--expected-version", 1, *critique(evidence="New trace"))
        report = self.on_pass("R1", *REPORT, "--critique", observation["event_id"],
                              "--critique", stable["event_id"], "--critique", changed["event_id"])

        # The original FIND is stale. OBSERVE's evidence lives outside its finding snapshot.
        shown = self.root("show", report["id"], "--citations")
        self.assertEqual(shown["critique"], report["critique"])
        self.assertEqual(shown["unchanged_finds"], {stable["event_id"]: dict(id=stable["id"], version=stable["version"])})
        self.assertEqual(self.root("show", changed["event_id"])["record"]["version"], changed["version"])
        self.assertEqual(self.root("show", observation["event_id"])["evidence"], "New trace")
        self.root("validate", shown["id"], "--expected-version", shown["version"])

    def test_report_requires_nonblank_text(self):
        """Missing or blank summaries leave the pass available for a valid report."""
        self.begin_build()
        finding = self.find()
        args = ("report", "--critique", finding["event_id"])
        self.assertIn("--text", self.on_pass("R1", *args, expected_exit=2))
        self.assertIn("non-empty", self.on_pass("R1", *args, "--text", "  ", expected_exit=2))

        self.report_and_validate(finding)

    def test_partial_and_repeated_rejections_preserve_only_eligible_events(self):
        """Reject two events on the same finding in stages, then require new critique on that pass."""
        self.begin_build()
        self.report_and_validate(self.find())
        self.start()

        # The follow-up pass allows both find and observe to contribute distinct events.
        finding = self.find()
        observe = self.on_pass("R1", "observe", finding["id"], "--expected-version", 1, *critique("NIT"))
        find_event, observe_event = finding["event_id"], observe["event_id"]
        observation_only = (*REPORT, "--critique", observe_event)

        # Try missing and repeated citations. Failed reports must leave even the event log unchanged.
        before = self.root("export")
        invalid_extras = (
            (),
            ("--critique", observe_event),
            ("--critique", find_event, "--critique", find_event),
        )
        for extra in invalid_extras:
            self.assertIn("exactly once", self.on_pass("R1", *observation_only, *extra, expected_exit=1))
        self.assertEqual(self.root("export"), before)

        # Cite in reverse order. Exclusions must identify distinct cited events, even for one finding.
        both_events = self.on_pass("R1", *observation_only, "--critique", find_event)
        reject = ("reject", both_events["id"], "--expected-version", 1, "--reason", "Unsupported finding")
        before = self.root("export")
        for invalid in ((finding["id"],), (find_event, "--invalid-critique", find_event)):
            self.assertIn("distinct --invalid-critique", self.root(*reject, "--invalid-critique", *invalid, expected_exit=1))
        self.assertEqual(self.root("export"), before)

        # Exclude just the find. The original report retains both citations, but only observe can be reused.
        rejected = self.root(*reject, "--invalid-critique", find_event)
        self.assertEqual(rejected["invalid_critique"], [find_event])
        self.assertEqual(rejected["critique"], [observe_event, find_event])
        todo = self.call("R1", "todo")
        self.assertIn({"command": "report", "pass": both_events["pass"], "critique": [observe_event]}, todo["actions"])
        self.assertIn("exactly once", self.on_pass("R1", *observation_only, "--critique", find_event, expected_exit=1))

        # Reject the remaining event in the correction. Both exclusions now apply to this pass.
        remaining = self.on_pass("R1", *observation_only)
        self.root(
            "reject", remaining["id"], "--expected-version", 1, "--reason", "Insufficient evidence",
            "--invalid-critique", observe_event,
        )
        correction, = self.call("R1", "todo", "--current")["reports"]
        self.assertEqual(correction["reason"], "Insufficient evidence")
        self.assertEqual(correction["invalid_critique"], [observe_event])
        self.assertEqual([a["command"] for a in self.call("R1", "todo")["actions"]], ["find"])
        self.assertIn("fresh critique", self.on_pass("R1", *observation_only, expected_exit=1))
        self.assertIn("outstanding reports", self.start(expected_exit=1))

        # A fresh event completes the same pass. Exclusions leave the original finding and history intact.
        self.report_and_validate(self.find())
        self.assertEqual(self.root("show", finding["id"])["status"], "OPEN")
        self.assertEqual(self.root("show", find_event)["record"]["evidence"], finding["evidence"])

    def test_rejected_report_requires_explicit_critique_exclusions(self):
        """A missing exclusion list must not allow reuse of potentially invalid citations."""
        self.begin_build()
        finding = self.find()
        correction = (*REPORT, "--pass", finding["pass"], "--critique", finding["event_id"])
        report = self.call("R1", *correction)
        key = report["id"]
        self.root("reject", key, "--expected-version", report["version"], "--reason", "PRIVATE")

        # A prose-only rejection records an empty list and keeps the original event eligible.
        rejected = self.root("show", key)
        self.assertEqual(rejected["invalid_critique"], [])
        action = {"command": "report", "pass": finding["pass"], "critique": [finding["event_id"]]}
        self.assertIn(action, self.call("R1", "todo", "--current")["actions"])

        # Damage only the current snapshot. Both correction paths must fail without revealing its contents.
        del rejected["invalid_critique"]
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("UPDATE records SET data=? WHERE id=?", (json.dumps(rejected), key))
            db.commit()
        before = self.database.read_bytes()
        for request in (("todo", "--current"), correction):
            with self.subTest(command=request[0]):
                error = self.call("R1", *request, expected_exit=1)
                self.assertIn("invalid_critique", error)
                self.assertNotIn("PRIVATE", error)
                self.assertNotIn(key, error)
                self.assertEqual(self.database.read_bytes(), before)

    def test_invalid_initial_critique_requires_fresh_find_without_leaking_reason(self):
        self.begin_build()
        first = self.find()
        report = self.on_pass("R1", *REPORT, "--critique", first["event_id"])
        self.root("reject", report["id"], "--expected-version", 1, "--reason", "PRIVATE",
                  "--invalid-critique", first["event_id"])
        self.assertNotIn("PRIVATE", str(self.call("R1", "todo", "--full")))
        self.assertNotIn("PRIVATE", str(self.call("R1", "show", report["id"])))
        self.assertIn("fresh critique", self.on_pass("R1", *REPORT, "--critique", first["event_id"], expected_exit=1))
        self.report_and_validate(self.find())

    def test_initial_rejection_enables_correction_without_exposing_reason(self):
        """Return only the report prose for correction while the other reviewer still owes a report."""
        self.begin_build()
        self.assign("R2")
        finding = self.find()
        other = self.find("R2")

        original_report = self.on_pass("R1", "report", "--critique", finding["event_id"], "--text", "Approved. Signing off.")
        pending = self.call("R1", "todo")
        self.assertFalse(pending["actions"])
        self.assertTrue(pending["waiting_for"])

        # Root decides by report ID. A cited event ID points to evidence and cannot select a report.
        root = self.root("todo")
        for command in ("validate", "reject"):
            self.assertIn({"command": command, "id": original_report["id"], "expected_version": 1}, root["actions"])
            options = ("--reason", "Sign-off") if command == "reject" else ()
            error = self.root(command, finding["event_id"], "--expected-version", 1, *options, expected_exit=1)
            self.assertIn("REPORT_ID", error)
        self.assertEqual(self.root("show", original_report["id"])["text"], original_report["text"])
        self.assertEqual(self.root("show", original_report["critique"][0])["finding_id"], finding["id"])
        self.assertTrue(any(other["pass"] in wait for wait in root["waiting_for"]))
        self.assertEqual(root["closure_blockers"], self.root("preflight")["problems"])
        self.assertIn("outstanding reports", self.start(expected_exit=1))
        self.assertIn("outstanding reports", self.release(expected_exit=1))

        # A prose-only rejection preserves the original citation and hides the reason in every initial view.
        marker = "HIDDEN_ROOT_REASON"
        rejection = self.root("reject", original_report["id"], "--expected-version", 1, "--reason", marker)
        self.assertEqual(self.root("show", original_report["id"])["reason"], marker)
        for args in (("todo",), ("todo", "--current"), ("todo", "--full")):
            todo = self.call("R1", *args)
            self.assertNotIn(marker, str(todo))
            self.assertEqual(todo["reports"][0]["status"], "REJECTED")
            self.assertEqual(todo["project_access"], "read_if_authorized_by_root")
            self.assertTrue(any("root" in wait for wait in todo["waiting_for"]))
            self.assertIn(original_report["pass"], todo["awaiting_report"])
            self.assertIn({"command": "report", "pass": original_report["pass"], "critique": [finding["event_id"]]}, todo["actions"])
        visible = self.call("R1", "show", original_report["id"])
        self.assertEqual(visible["status"], "REJECTED")
        self.assertEqual(visible["version"], rejection["version"])
        self.assertNotIn(marker, str(visible))
        self.assertNotIn(marker, str(self.call("R1", "history", "--mine")))
        self.assertNotIn(marker, self.call("R1", "show", rejection["event_id"], expected_exit=1))

        # The old report version is stale. R1 must correct the same pass before starting another.
        self.assertIn("version conflict", self.root("validate", original_report["id"], "--expected-version", 1, expected_exit=1))
        self.assertIn("outstanding reports", self.start(expected_exit=1))
        self.report_and_validate(finding)
        self.assertEqual(self.call("R1", "todo")["project_access"], "none")
        self.start()
        self.assertEqual(self.call("R1", "todo", "--full")["project_access"], "read")

    def test_only_own_current_critique_and_explicit_validation_count(self):
        self.begin_build()
        self.assign("R2")
        finding = self.find()
        other = self.find("R2")

        # Distinguish a missing argument from a foreign event or a finding ID.
        report = (*REPORT, "--critique", finding["event_id"])
        error = self.on_pass("R1", *REPORT, expected_exit=2)
        self.assertIn("--critique", error)
        self.assertIn("exactly once", self.on_pass("R1", *REPORT, "--critique", other["event_id"], expected_exit=1))
        self.assertIn("exactly once", self.on_pass("R1", *REPORT, "--critique", finding["id"], expected_exit=1))

        # Repeat on fresh passes to rule out reusing either initial or follow-up critique.
        self.report_and_validate(finding)
        self.start()
        self.assertIn("fresh critique", self.on_pass("R1", *report, expected_exit=1))
        review = self.find()
        self.report_and_validate(review)
        self.start()
        self.assertIn("fresh critique", self.on_pass("R1", *REPORT, "--critique", review["event_id"], expected_exit=1))
        self.assertIn("outstanding reports", self.release(expected_exit=1))

    def test_superseded_pass_cannot_change_or_certify_the_new_checkpoint(self):
        self.begin_build()
        self.report_and_validate(self.find())
        self.start()
        finding = self.find()
        self.report_and_validate(finding)
        self.publish()

        # Use the latest finding version so only the reviewer pass is stale.
        fixed = self.on_pass("W1", "fix", finding["id"], "--expected-version", 2, "--evidence", "Guarded")
        target = (finding["id"], "--expected-version", fixed["version"])
        old_pass = finding["pass"]
        self.assertIn("use the current pass", self.find(at=old_pass, expected_exit=1))
        for command in ("verify", "reopen"):
            self.assertIn("use the current pass", self.on_pass("R1", command, *target, "--evidence", "Old trace", at=old_pass, expected_exit=1))
        self.assertIn("use the current pass", self.on_pass("R1", "observe", *target, *critique(), at=old_pass, expected_exit=1))
        self.assertIn("use the current pass", self.on_pass("R1", *REPORT, "--critique", finding["event_id"], at=old_pass, expected_exit=1))
        self.assertIn("outstanding reports", self.release(expected_exit=1))

        self.report_and_validate(self.find())
        self.release()

    def test_review_only_and_close_rechecks_preflight(self):
        """A late review invalidates a ready preflight. Close must recheck both findings and integration."""
        self.initialize("review")
        self.assign("W1", "writer", expected_exit=1)
        self.assign("R1")
        finding = self.find()

        # Reviewers can raise findings but cannot defend them or inspect root-only session views.
        self.on_pass("R1", "defend", finding["id"], "--expected-version", 1, "--evidence", "Wrong role", expected_exit=1)
        self.call("R1", "export", expected_exit=1)
        self.call("R1", "preflight", expected_exit=1)

        self.report_and_validate(finding)
        accepted = self.accept(finding)
        self.release()
        self.record_check()
        self.integrate()
        self.assertTrue(self.root("preflight")["ready"])
        # Save the version to simulate a delayed integration request based on the original review.
        before_restart = self.root("todo")["version"]

        # A review after preflight introduces a new open issue and invalidates prior integration.
        self.start()
        late = self.find()
        self.report_and_validate(late)
        self.release()
        self.assertIn("OPEN", self.session_change("close", expected_exit=1))
        self.assertFalse(self.root("preflight")["ready"])

        # Accepting the late issue still leaves integration outstanding.
        accepted_late = self.accept(late)
        self.assertFalse(self.root("preflight")["ready"])
        self.assertIn("review integrated result", self.session_change("close", expected_exit=1))
        stale = self.root("integrate", "--expected-version", before_restart, "--evidence", "Old review", expected_exit=1)
        self.assertIn("version conflict", stale)

        # Both findings can recur even when integration or closure is the only remaining step.
        reopen = [dict(command="reopen", id=item["id"], expected_version=item["version"]) for item in (accepted, accepted_late)]
        todo = self.root("todo")
        self.assertCountEqual(todo["actions"][:-1], reopen)
        self.assertEqual(todo["actions"][-1], {"command": "integrate", "expected_version": todo["version"]})
        self.integrate()
        ready = self.root("todo")
        self.assertCountEqual(ready["actions"][:-1], reopen)
        self.assertEqual(ready["actions"][-1], {"command": "close", "expected_version": ready["version"]})
        self.session_change("close")

    def test_check_receipt_omits_prior_evidence_but_keeps_the_session_snapshot(self):
        """Only the latest check travels in the reply. Storage and version fences still cover the whole session."""
        brief = "BRIEF " * 500
        unit = "UNIT " * 500
        lint = "LINT " * 500
        self.root("init", "--brief", brief, "--constraints", "Offline", "--mode", "review", "--check", "unit", "--check", "lint")
        self.assign("R1")
        finding = self.find()
        self.report_and_validate(finding)
        self.accept(finding)
        self.release()
        first = self.session_change("check", "unit", "--evidence", unit)
        second = self.root("check", "lint", "--evidence", lint, "--expected-version", first["version"])

        # A check receipt must identify the exact transition without repeating earlier payloads.
        self.assertEqual((second["name"], second["evidence"]), ("lint", lint))
        self.assertNotIn("checks", second)
        self.assertNotIn("UNIT", str(second))
        self.assertNotIn("BRIEF", str(second))
        self.assertEqual(second["version"], first["version"] + 1)
        self.assertEqual(second["previous_revision"], first["revision"])
        current = self.root("todo", "--current")
        for field in ("kind", "id", "version", "revision", "mode", "submission", "status", "phase", "checkpoint", "epoch", "recovery", "project_access"):
            self.assertEqual(second[field], current[field])
        event = self.root("show", second["event_id"])
        self.assertEqual(event["command"], "check")
        self.assertEqual(event["record"]["checks"], {"unit": unit, "lint": lint})
        self.assertEqual(event["record"]["brief"], brief)
        self.assertEqual(event["record"]["version"], second["version"])

        # A stale rerun leaves integration valid. A successful rerun invalidates it and preserves both earlier snapshots.
        integrated = self.integrate()
        rerun = ("check", "unit", "--evidence", "Rerun passed", "--expected-version")
        self.assertIn("version conflict", self.root(*rerun, second["version"], expected_exit=1))
        self.assertTrue(self.root("preflight")["ready"])
        self.root(*rerun, integrated["version"])
        saved = self.root("todo", "--full")
        self.assertIsNone(saved["integration"])
        self.assertEqual(saved["checks"], {"unit": "Rerun passed", "lint": lint})
        history = [event["record"]["checks"] for event in self.root("history", "--mine") if event["command"] == "check"]
        self.assertEqual(history, [{"unit": unit, "lint": None}, {"unit": unit, "lint": lint}, saved["checks"]])

    def test_invalidate_check_requires_fresh_evidence_and_integration(self):
        """A failed rerun at the same checkpoint withdraws only the affected check."""
        self.root("init", "--mode", "review", "--brief", "Check retries", "--constraints", "Offline", "--check", "unit", "--check", "lint")
        self.assign("R1")

        # An active reviewer with the current version still cannot withdraw a passing check.
        unit = self.session_change("check", "unit", "--evidence", "Timeout test passed")
        reason = "Timeout test failed on rerun"
        withdraw = ("invalidate-check", "unit", "--reason", reason)
        denied = self.call("R1", *withdraw, "--expected-version", unit["version"], expected_exit=1)
        self.assertIn("root required", denied)
        self.assertEqual(self.root("todo")["version"], unit["version"])

        finding = self.find()
        self.report_and_validate(finding)
        self.accept(finding)
        self.release()
        lint = self.session_change("check", "lint", "--evidence", "Clean")
        integrated = self.integrate()

        # A stale request or an unknown check must leave the completed review intact.
        self.root("invalidate-check", "unit", "--reason", "  ", "--expected-version", integrated["version"], expected_exit=2)
        self.assertIn("version conflict", self.root(*withdraw, "--expected-version", lint["version"], expected_exit=1))
        self.assertIn("unknown check", self.session_change("invalidate-check", "other", "--reason", reason, expected_exit=1))
        self.assertTrue(self.root("preflight")["ready"])

        # Preserve the reason in history without carrying stale evidence into the next decision.
        receipt = self.root(*withdraw, "--expected-version", integrated["version"])
        self.assertEqual((receipt["name"], receipt["reason"]), ("unit", reason))
        event = self.root("show", receipt["event_id"])
        self.assertEqual((event["name"], event["reason"]), ("unit", reason))
        current = self.root("todo", "--current")
        self.assertEqual(current["checkpoint"], integrated["checkpoint"])
        self.assertEqual(current["checks"], {"unit": None, "lint": "Clean"})
        self.assertIsNone(current["integration"])
        self.assertIn(dict(command="check", name="unit", expected_version=receipt["version"]), current["actions"])
        self.assertIn("no passing evidence", self.session_change(*withdraw, expected_exit=1))
        self.assertIn("run check unit", self.root("preflight")["problems"])
        self.assertIn("run check unit", self.integrate(expected_exit=1))
        self.assertIn("run check unit", self.session_change("close", expected_exit=1))

        # Replacing the evidence restores the check alone. Root must integrate again.
        self.session_change("check", "unit", "--evidence", "Timeout test passed on rerun")
        self.assertIn("review integrated result", self.session_change("close", expected_exit=1))
        self.integrate()
        self.session_change("close")

    def test_notice_required_even_after_resolution(self):
        self.initialize("review")
        self.assign("R1")
        finding = self.find()
        self.report_and_validate(finding)
        self.root("block", finding["id"], "--expected-version", 1, "--missing", "Trace", "--resume", "Provide timeout trace")
        notice = self.root("todo")["notices"][0]

        # Resolution leaves the delivery obligation intact.
        self.root("reopen", finding["id"], "--expected-version", 2, "--evidence", "Received trace")
        self.accept(self.root("show", finding["id"]))
        self.release()
        self.record_check()
        self.assertIn("deliver notice", self.integrate(expected_exit=1))
        self.assertIn("deliver notice", self.session_change("close", expected_exit=1))

        self.root("deliver", notice["id"], "--expected-version", notice["version"], "--evidence", "User notified")
        self.assertFalse(self.root("preflight")["ready"])
        self.integrate()
        self.assertTrue(self.root("preflight")["ready"])

        self.session_change("close")
        self.assertIn("session ended", self.root("deliver", notice["id"], "--expected-version", 2, "--evidence", "Repeat", expected_exit=1))

    def assert_single_delivery(self, notice):
        """Retry the only notice with its current version so the delivery guard must protect the original evidence."""
        deliver = ("deliver", notice["id"], "--expected-version")
        delivered = self.root(*deliver, notice["version"], "--evidence", "User notified")
        self.assertEqual(delivered["status"], "DELIVERED")
        error = self.root(*deliver, delivered["version"], "--evidence", "Replacement", expected_exit=1)
        self.assertIn("notice already delivered", error)
        expected = dict(notice, status="DELIVERED", version=notice["version"] + 1, evidence="User notified")
        self.assertEqual(self.root("todo", "--full")["notices"], [expected])

    def test_only_root_can_confirm_due_delivery_after_stop(self):
        self.begin_build()
        finding = self.find()
        self.root("block", finding["id"], "--expected-version", 1, "--missing", "Trace", "--resume", "Provide timeout trace")
        notice, = self.root("todo", "--full")["notices"]

        # Even STOP during reconciliation must preserve the new epoch and the
        # ability to record notification, without reopening any project access.
        self.epoch = self.session_change("recover", "--reason", "Restore")["epoch"]
        stopped = self.session_change("stop", "--reason", "User boundary")
        # The default receipt still includes the full session and finding snapshots.
        self.assertEqual(stopped["reason"], "User boundary")
        self.assertEqual(stopped["outstanding"], [self.root("show", finding["id"])])
        todo = self.root("todo")
        self.assertEqual(todo["actions"], [{"command": "deliver", "id": notice["id"], "expected_version": 1}])
        self.assertEqual(todo["project_access"], "none")
        self.assertEqual(self.root("status")["due_notices"], 1)
        self.assertFalse(self.call("W1", "todo")["actions"])
        args = ("deliver", notice["id"], "--evidence", "User notified", "--expected-version")
        self.call("W1", *args, 1, expected_exit=1)
        self.assertIn("version conflict", self.root(*args, 2, expected_exit=1))
        self.epoch = "stale"
        self.assertIn("epoch", self.root(*args, 1, expected_exit=1))
        self.epoch = stopped["epoch"]
        self.session_change("reconcile", "--evidence", "Late reconciliation", expected_exit=1)

        # After delivery, live advice changes and the stop record stays intact.
        self.assert_single_delivery(notice)
        after = self.root("todo", "--full")
        self.assertFalse(after["actions"])
        self.assertEqual(after["status"], "STOPPED")
        self.assertEqual(self.root("status")["due_notices"], 0)
        self.assertEqual(after["problems_at_stop"], stopped["problems"])
        self.assertIn(f"deliver notice {notice['id']}", after["problems_at_stop"])
        self.assertNotIn(f"deliver notice {notice['id']}", after["closure_blockers"])
        self.assertEqual(after["closure_blockers"], self.root("preflight")["problems"])

    def test_compact_stop_preserves_snapshot_and_revision_fences(self):
        """A finding can arrive after root caches the session without changing its version."""
        self.begin_build()
        evidence = "Timeout sent POST twice. " * 400
        finding = self.on_pass("R1", "find", *critique(evidence=evidence))
        blocked = self.root("block", finding["id"], "--expected-version", 1, "--missing", "Trace", "--resume", "Provide timeout trace")
        cached = self.root("todo", "--current")
        notice, = cached["notices"]
        late = self.find()

        # Reject unauthorized and stale writes, then use the cached session version with a stale revision.
        stop = ("stop", "--compact", "--reason", "User boundary", "--expected-version")
        self.call("W1", *stop, cached["version"], expected_exit=1)
        self.assertIn("version conflict", self.root(*stop, cached["version"] - 1, expected_exit=1))
        before = self.root("status")
        receipt = self.root(*stop, cached["version"])
        self.assertEqual(receipt["previous_revision"], before["revision"])
        self.assertNotEqual(receipt["previous_revision"], cached["revision"])
        self.assertEqual(receipt["revision"], self.root("status")["revision"])
        self.assertEqual((receipt["id"], receipt["version"], receipt["status"]), (cached["id"], cached["version"] + 1, "STOPPED"))

        # Keep enough detail to identify both findings while bounding the cost of large evidence.
        self.assertCountEqual(receipt["outstanding"], [
            dict(id=blocked["id"], version=blocked["version"], owner="W1", status="BLOCKED"),
            dict(id=late["id"], version=late["version"], owner="W1", status="OPEN"),
        ])
        encoded = json.dumps(receipt)
        self.assertNotIn(evidence, encoded)
        self.assertLess(len(encoded), len(evidence))

        # Delivery changes live blockers only. Full reads and the exported event must retain the original snapshot.
        self.assert_single_delivery(notice)
        full = self.root("todo", "--full")
        self.assertEqual(full["problems_at_stop"], receipt["problems"])
        self.assertIn(f"deliver notice {notice['id']}", receipt["problems"])
        self.assertNotIn(f"deliver notice {notice['id']}", full["closure_blockers"])
        self.assertCountEqual(full["outstanding"], [self.root("show", item["id"]) for item in (blocked, late)])
        self.assertIn(evidence, [item["evidence"] for item in full["outstanding"]])

        exported = self.root("export")
        saved = next(record for record in exported["records"] if record["id"] == receipt["id"])
        event = next(event for event in exported["events"] if event["event_id"] == receipt["event_id"])
        self.assertEqual(saved, event["record"])
        self.assertEqual(saved["outstanding"], full["outstanding"])
        self.assertEqual(saved["problems"], receipt["problems"])

    def test_nested_reviewers_inherit_owner_and_read_only_limits(self):
        """Root supplies a narrower scope here. The CLI enforces owner inheritance and root-only release."""
        self.begin_two_writer_build()

        # An initial reviewer cannot delegate. After publication its child must inherit the same owner.
        nested = ("child", "reviewer", "--parent", "R1")
        self.assertIn("acknowledge", self.assign(*nested, "--owner", "W1", expected_exit=1))
        self.validate_initial_reviews()
        self.publish()
        self.assertIn("select an assigned owner", self.assign(*nested, "--owner", "W2", expected_exit=1))
        parent = self.assignment("R1")
        child = self.assign(*nested, scope="client.py:42")
        self.assertEqual((parent["scope"], child["scope"]), ("client.py", "client.py:42"))
        self.assertEqual(child["owner"], parent["owner"])
        self.report_and_validate(self.find("child"), "child")
        self.start("child")

        # Check both read and mutation boundaries with a valid finding from each owner.
        own = self.find("child")
        other = self.find("R2")
        self.assertEqual(own["owner"], "W1")
        for actor in ["W1", "child"]:
            self.assertNotIn(other["id"], str(self.call(actor, "todo")))
            self.call(actor, "show", other["id"], expected_exit=1)
            self.call(actor, "history", other["id"], expected_exit=1)

        self.on_pass("W1", "fix", other["id"], "--expected-version", 1, "--evidence", "Guarded", expected_exit=1)
        self.on_pass("child", "defend", own["id"], "--expected-version", 1, "--evidence", "Guarded", expected_exit=1)
        self.root("merge", own["id"], other["id"], "--expected-version", 1, "--other-version", 1,
                  "--severity", "MAJOR", "--reason", "Same trace", expected_exit=1)

        # Clear the child's report gate so only the caller changes between release attempts.
        self.report_and_validate(own, "child")
        release = ("release", "child", "--expected-version", self.assignment("child")["version"])
        for actor in ("W1", "R1"):
            self.call(actor, *release, expected_exit=1)
        self.assertFalse(self.root(*release)["active"])



    # ------------------------------
    # Exclusive project access and publication
    # ------------------------------

    def test_low_effort_is_build_only(self):
        """Review-only sessions always start with isolated assessments."""
        self.assertIn("--mode build", self.initialize("review", "--low-effort", expected_exit=1))
        self.initialize("review")
        self.session_change("root-find", *critique())
        self.assertEqual(self.assign("R1")["phase"], "initial")
        self.assertFalse(self.call("R1", "todo", "--current")["findings"])

    def test_low_effort_defers_reviewers_until_first_publication(self):
        """Handoff and resealing need no reviewers. After publication, switching and integration require coverage of both owners."""
        self.initialize("build", "--low-effort")
        self.assign("W1", "writer")
        self.assign("W2", "writer")
        self.assert_active_writer(None)
        self.assertIn("publish", self.assign("early", "reviewer", "--owner", "W1", expected_exit=1))
        todo = self.root("todo")
        self.assertFalse(any(action["command"] == "assign" for action in todo["actions"]))
        self.assertCountEqual([action["name"] for action in todo["actions"] if action["command"] == "switch"], ["W1", "W2"])

        # A sealed candidate still belongs to WRITE and is discarded on another switch.
        self.session_change("switch", "W1")
        self.session_change("switch", "W2")
        self.assert_active_writer("W2")
        discarded = self.submit("W2")
        self.assertIn("wait for REVIEW", self.assign("early", "reviewer", "--owner", "W1", expected_exit=1))
        self.session_change("switch", "W2")
        self.assertIn("sealed candidate", self.session_change("advance", "--submission", discarded["id"], expected_exit=1))
        draft = self.submit("W2")
        self.session_change("advance", "--submission", draft["id"])

        # No initial report or START. Reviewers see the integrated submission on their first pass.
        actions = self.root("todo")["actions"]
        self.assertCountEqual([action["owner"] for action in actions if action.get("role") == "reviewer"], ["W1", "W2"])
        self.assertNotIn("switch", [action["command"] for action in actions])
        self.record_check()
        self.assertIn("assign reviewer", self.integrate(expected_exit=1))
        for writer, reviewer in (("W1", "R1"), ("W2", "R2")):
            self.assertIn(f"assign reviewer for {writer}", self.session_change("switch", "W1", expected_exit=1))
            self.assign(reviewer, "reviewer", "--owner", writer)
            current = self.call(reviewer, "todo", "--current")
            self.assertEqual((current["assignment_phase"], current["project_access"], current["submission"]), ("review", "read", draft["id"]))
            self.assertIn("missing validated report", self.session_change("switch", "W1", expected_exit=1))
            self.report_and_validate(self.find(reviewer), reviewer)

        # Release only covers this checkpoint. The next publication requires a restart.
        self.release()
        self.publish()
        self.assertIn("missing current review for R1", self.session_change("switch", "W1", expected_exit=1))
        self.assertEqual(self.start()["phase"], "review")

    def test_low_effort_nested_review_requires_parent_report(self):
        """Both reviewers start in review, but only an assessed parent can request a nested review."""
        self.initialize("build", "--low-effort")
        self.assign("W1", "writer")
        self.publish()
        self.assign("R1")
        nested = ("child", "reviewer", "--parent", "R1")
        self.assertIn("acknowledge", self.assign(*nested, expected_exit=1))
        finding = self.find()
        self.report_and_validate(finding)
        child = self.assign(*nested)
        self.assertEqual((child["owner"], child["phase"]), ("W1", "review"))

        # A first-pass OBSERVE qualifies as critique, but still needs validation and release.
        observation = self.on_pass("child", "observe", finding["id"], "--expected-version", finding["version"], *critique())
        self.assertIn("outstanding reports", self.release("child", expected_exit=1))
        self.report_and_validate(observation, "child")
        self.accept(observation)
        self.release("child")
        self.release()
        self.record_check()
        self.integrate()
        self.session_change("close")

    def test_low_effort_recovery_preserves_first_publication_boundary(self):
        """Recover before publication, between publication and staffing, then after a validated report."""
        def recover(*, has_published):
            """Check root's publication history while pending reconciliation blocks switching."""
            recovered = self.session_change("recover", "--reason", "External edit")
            self.epoch = recovered["epoch"]
            self.assertIsNone(recovered["submission"])
            pending = self.root("todo", "--current")
            self.assertEqual(pending["recovery"], "PENDING")
            self.assertIs(pending["has_published"], has_published)
            self.assertIn("reconcile", self.session_change("switch", "W1", expected_exit=1))
            self.session_change("reconcile", "--evidence", "Checked edit against scope")

        self.initialize("build", "--low-effort")
        self.assign("W1", "writer")
        self.session_change("switch", "W1")
        self.submit()
        recover(has_published=False)
        self.assertIn("publish", self.assign("early", expected_exit=1))
        self.publish()

        recover(has_published=True)
        self.assertIn("assign reviewer for W1", self.session_change("switch", "W1", expected_exit=1))
        self.assertEqual(self.assign("R1")["phase"], "review")
        # Reviewers can inspect the reconciled project before a new submission exists.
        current = self.call("R1", "todo", "--current")
        self.assertEqual(current["project_access"], "read")
        self.assertIsNone(current["submission"])
        self.report_and_validate(self.find())
        self.session_change("switch", "W1")

        recover(has_published=True)
        self.assertEqual(self.assignment("R1")["phase"], "review")
        self.assertNotIn("switch", [action["command"] for action in self.root("todo")["actions"]])
        self.assertIn("missing validated report", self.session_change("switch", "W1", expected_exit=1))
        self.report_and_validate(self.find())
        self.publish()

    def test_switch_waits_for_coverage_and_validation_then_excludes_readers(self):
        """Fill the second owner's coverage gap one step at a time before switching to W1."""
        self.begin_build()
        self.assign("W2", "writer")
        self.assert_active_writer(None)
        writer = self.call("W1", "todo")
        self.assertFalse(writer["actions"])
        self.assertTrue(writer["waiting_for"])
        self.assertEqual(writer["project_access"], "none")
        self.assertIn("active writer", self.submit(at=writer["pass"], expected_exit=1))

        # R1 can finish while W2 lacks a reviewer. That gap blocks even a switch to W1.
        reviewer = self.call("R1", "todo", "--full")
        self.assertEqual((reviewer["checkpoint"], reviewer["phase"], reviewer["project_access"]), ("C1", "REVIEW", "read"))
        self.assertEqual(reviewer["assignment_phase"], "initial")
        self.assertEqual(reviewer["assignment"]["phase"], "initial")
        self.report_and_validate(self.find())
        root = self.root("todo")
        self.assertEqual(root["project_access"], "read")
        self.assertIn({"command": "assign", "role": "reviewer", "owner": "W2", "expected_version": root["version"]}, root["actions"])
        self.assertNotIn("switch", [action["command"] for action in root["actions"]])
        self.assertIn("assign reviewer for W2", self.session_change("switch", "W1", expected_exit=1))

        # Assigning R2 and submitting a report each leave validation outstanding.
        self.assign("R2", "reviewer", "--owner", "W2")
        self.assertIn("missing validated report", self.session_change("switch", "W1", expected_exit=1))
        finding = self.find("R2")
        report = self.on_pass("R2", *REPORT, "--critique", finding["event_id"])
        self.assertEqual(self.call("R2", "todo")["project_access"], "none")
        self.assertIn("missing validated report", self.session_change("switch", "W1", expected_exit=1))

        # Only validation makes both writers selectable.
        self.root("validate", report["id"], "--expected-version", report["version"])
        root = self.root("todo")
        for actor in ("W1", "W2"):
            self.assertIn({"command": "switch", "name": actor, "expected_version": root["version"]}, root["actions"])

        # The switch issues a fresh pass and leaves only W1 with project access.
        active = self.session_change("switch", "W1")
        self.assertNotEqual(active["pass"], writer["pass"])
        self.assert_active_writer("W1")
        writer = self.call("W1", "todo")
        self.assertEqual(writer["project_access"], "write")
        self.assertIn({"command": "submit", "pass": active["pass"]}, writer["actions"])
        for actor in ("root", "R1", "R2", "W2"):
            todo = self.call(actor, "todo")
            self.assertEqual((todo["phase"], todo["project_access"]), ("WRITE", "none"))
            self.assertTrue(todo["waiting_for"])
            if actor == "root":
                switch = {"command": "switch", "name": "W2", "expected_version": todo["version"]}
                blocks = [
                    {"command": "block", "id": finding["id"], "expected_version": finding["version"]}
                    for finding in todo["findings"]
                ]
                self.assertCountEqual(todo["actions"], [switch, *blocks])
            else:
                self.assertFalse(todo["actions"])

        # Check enforcement as well as the advertised actions. W1 has yet to seal a candidate.
        self.assertIn("wait for REVIEW", self.find(expected_exit=1))
        self.assertIn("wait for REVIEW", self.start(expected_exit=1))
        self.assertIn("wait for REVIEW", self.release(expected_exit=1))
        self.assertIn("wait for REVIEW", self.assign("late", "reviewer", "--owner", "W1", expected_exit=1))
        self.assertIn("wait for REVIEW", self.session_change("check", "unit", "--evidence", "Old run", expected_exit=1))
        self.assertIn("wait for REVIEW", self.session_change("invalidate-check", "unit", "--reason", "Old run", expected_exit=1))
        self.assertIn("current sealed candidate", self.session_change("advance", expected_exit=1))
        self.assertIn("wait for root switch", self.submit("W2", expected_exit=1))
        self.on_pass("W2", "defend", finding["id"], "--expected-version", 1, "--evidence", "Prior trace", expected_exit=1)

    def test_root_can_block_and_deliver_during_write(self):
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        self.session_change("switch", "W1")
        self.assertEqual(self.root("todo")["actions"], [{"command": "block", "id": finding["id"], "expected_version": 1}])
        block = ("block", finding["id"], "--missing", "Trace", "--resume", "Provide timeout trace")
        blocked = self.root(*block, "--expected-version", 1)
        todo = self.root("todo", "--full")
        notice, = todo["notices"]
        self.assertEqual(todo["actions"], [{"command": "deliver", "id": notice["id"], "expected_version": notice["version"]}])

        # A second block at the current version must neither replace the notice nor create another one.
        error = self.root(*block, "--expected-version", blocked["version"], expected_exit=1)
        self.assertIn("reopen before blocking", error)
        self.assertEqual(self.root("todo", "--full")["notices"], [notice])
        self.assert_single_delivery(notice)
        self.assertFalse(self.root("todo")["actions"])
        self.assert_active_writer("W1")

    def test_root_reopen_rejects_reviewer_pass_in_both_phases(self):
        """Only the reviewer uses a pass. Root must omit it even when the pass is current."""
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        self.publish()
        reviewer_pass = self.assignment("R1")["pass"]
        accepted = self.accept(self.root("show", finding["id"]))
        action = ("reopen", finding["id"], "--evidence", "New trace", "--expected-version")
        reopened = self.call("R1", *action, accepted["version"], "--pass", reviewer_pass)
        self.assertEqual(reopened["status"], "OPEN")
        self.report_and_validate(self.find())

        # Recreate the same resolution before each phase so the pass is the only invalid input.
        for phase in ("REVIEW", "WRITE"):
            accepted = self.accept(reopened)
            if phase == "WRITE":
                self.session_change("switch", "W1")
            before = self.root("export")
            error = self.root(*action, accepted["version"], "--pass", reviewer_pass, expected_exit=1)
            self.assertIn("--pass", error)
            self.assertEqual(self.root("export"), before)
            reopened = self.root(*action, accepted["version"])
            self.assertEqual(reopened["status"], "OPEN")

    def test_root_can_reopen_resolutions_during_write_and_deliver_after_stop(self):
        """Contrary evidence can require an immediate notice before the next publication."""
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        self.publish()

        # Reach both resolutions at C2, then put W1 back in exclusive control.
        fixed = self.on_pass("W1", "fix", finding["id"], "--expected-version", 2, "--evidence", "Guarded POST")
        verified = self.on_pass("R1", "verify", finding["id"], "--expected-version", fixed["version"], "--evidence", "One POST")
        other = self.find()
        self.report_and_validate(other)
        accepted = self.accept(other)
        self.session_change("switch", "W1")

        for resolved in (verified, accepted):
            target = resolved["id"]
            action = dict(command="reopen", id=target, expected_version=resolved["version"])
            self.assertIn(action, self.root("todo")["actions"])
            args = ("reopen", target, "--expected-version", resolved["version"], "--evidence", "Writer reports duplicate POST")
            self.assertIn("wait for REVIEW", self.on_pass("R1", *args, expected_exit=1))
            self.assertIn("record unavailable", self.on_pass("W1", *args, expected_exit=1))
            reopened = self.root(*args)
            self.assertEqual((reopened["id"], reopened["status"]), (target, "OPEN"))
            blocked = self.root("block", target, "--expected-version", reopened["version"], "--missing", "Trace", "--resume", "Provide trace")
            self.assertEqual(blocked["status"], "BLOCKED")

        # A further gap reported after sealing has no notice ID. Preserve it alongside both due notices.
        self.submit()
        reason = ("User boundary. W1 owns refund retries. Duplicate payouts possible. Missing refund trace. "
                  "Resume when trace arrives. User notified in message 7.")
        self.assertEqual(self.root("todo")["project_access"], "none")
        stopped = self.session_change("stop", "--reason", reason)
        outstanding = [(item["id"], item["status"]) for item in stopped["outstanding"]]
        self.assertCountEqual(outstanding, [(finding["id"], "BLOCKED"), (other["id"], "BLOCKED")])
        menu = self.root("todo")
        notices = menu["notices"]
        self.assertCountEqual([notice["finding"] for notice in notices], [verified["id"], accepted["id"]])
        for notice in notices:
            delivery = dict(command="deliver", id=notice["id"], expected_version=notice["version"])
            self.assertIn(delivery, menu["actions"])
            self.root("deliver", notice["id"], "--expected-version", notice["version"], "--evidence", "User notified")
        self.assertEqual(self.root("status")["due_notices"], 0)
        self.assertEqual(self.root("todo", "--full")["reason"], reason)

    def test_active_writer_can_dispute_for_root_decision_in_review(self):
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        active = self.session_change("switch", "W1")
        self.assertIn({"command": "defend", "id": finding["id"], "expected_version": 1, "pass": active["pass"]},
                      self.call("W1", "todo")["actions"])
        disputed = self.on_pass("W1", "defend", finding["id"], "--expected-version", 1, "--evidence", "Two checkout IDs")
        self.assertEqual(disputed["status"], "DISPUTED")
        reopen = ("reopen", finding["id"], "--evidence", "Same checkout ID")
        self.assertNotIn("reopen", [action["command"] for action in self.root("todo")["actions"]])
        self.assertIn("wait for REVIEW", self.root(*reopen, "--expected-version", disputed["version"], expected_exit=1))

        # Publication bumps the version and lets root decide the dispute.
        draft = self.submit()
        self.session_change("advance", "--submission", draft["id"])
        todo = self.root("todo")
        target = dict(id=finding["id"], expected_version=disputed["version"] + 1)
        self.assertIn(dict(command="accept", session_version=todo["version"], **target), todo["actions"])
        self.assertIn(dict(command="reopen", **target), todo["actions"])
        self.assertEqual(self.root(*reopen, "--expected-version", target["expected_version"])["status"], "OPEN")

    def test_submit_seals_candidate_until_new_pass_or_publication(self):
        """Distinguish a stale pass, stale session version and withdrawn submission."""
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        switched = self.session_change("switch", "W1")
        active = self.call("W1", "todo")
        self.assertEqual((active["assignment_phase"], active["project_access"]), ("write", "write"))
        # The receipt carries the assignment version and root's cache cursor. Read the session version separately.
        current = self.root("todo", "--current")
        version = current["version"]
        self.assertEqual(switched["version"], active["version"])
        self.assertNotEqual(switched["version"], version)
        self.assertEqual(switched["revision"], current["revision"])

        # Sealing consumes the session version and pauses W1 even though the phase remains WRITE.
        first = self.submit()
        self.assertIn("wait for root switch", self.submit(at=first["pass"], expected_exit=1))
        self.assert_active_writer(None)
        sealed = self.root("todo", "--full")
        self.assertEqual(sealed["candidate"], first["id"])
        self.assertEqual(sealed["version"], version + 1)
        self.assertNotEqual(first["version"], sealed["version"])
        self.assertIn("version conflict", self.root("advance", "--submission", first["id"], "--expected-version", first["version"], expected_exit=1))
        self.assertIn({"command": "advance", "submission": first["id"], "expected_version": sealed["version"]}, sealed["actions"])
        self.assertIn({"command": "switch", "name": "W1", "expected_version": sealed["version"]}, sealed["actions"])
        self.assertEqual(self.root("preflight")["problems"], sealed["closure_blockers"])
        self.assertTrue(any("REVIEW" in problem for problem in sealed["closure_blockers"]))
        self.assertIn("wait for REVIEW", self.session_change("close", expected_exit=1))
        paused = self.call("W1", "todo")
        self.assertEqual((paused["assignment_phase"], paused["project_access"]), ("write", "none"))
        self.assertFalse(paused["actions"])
        self.assertIn("wait for root switch", self.submit(expected_exit=1))
        self.on_pass("W1", "defend", finding["id"], "--expected-version", 1, "--evidence", "Prior trace", expected_exit=1)
        self.assertIn("version conflict", self.root("advance", "--submission", first["id"], "--expected-version", version, expected_exit=1))

        # Switching back to the same writer replaces the pass and withdraws the first candidate.
        fresh = self.session_change("switch", "W1")
        self.assertNotEqual(fresh["pass"], first["pass"])
        self.assertIn("use the current pass", self.submit(at=first["pass"], expected_exit=1))
        self.assertIsNone(self.root("todo", "--full")["candidate"])
        second = self.submit()
        self.assertIn("current sealed candidate", self.session_change("advance", "--submission", first["id"], expected_exit=1))
        self.session_change("advance", "--submission", second["id"])
        self.assertEqual(self.root("todo")["submission"], second["id"])
        published = self.call("W1", "todo")
        self.assertEqual((published["assignment_phase"], published["project_access"]), ("write", "none"))

    def test_only_integrated_submission_is_shared(self):
        """Follow two private candidates through handoff and publish only W1's integrated work."""
        self.begin_two_writer_build()
        self.validate_initial_reviews()
        self.session_change("switch", "W2")
        private = self.submit("W2", changes="W2_PRIVATE")
        current = self.call("W2", "todo", "--current")
        self.assertEqual(private["revision"], current["revision"])
        sealed, = current["submissions"]
        self.assertEqual(sealed["id"], private["id"])
        prior = self.call("W2", "status")

        # Withdrawing W2's sealed draft must change its revision and remove the publication option.
        self.session_change("switch", "W1")
        self.assertNotEqual(self.call("W2", "status"), prior)
        self.assertFalse(self.call("W2", "todo", "--current")["submissions"])
        self.assertNotIn("advance", [action["command"] for action in self.root("todo")["actions"]])
        self.assertIn("current sealed candidate", self.session_change("advance", "--submission", private["id"], expected_exit=1))

        # W1 sees the submission event but the associated session update stays private to root.
        integrated = self.submit(changes="INTEGRATED")
        history = self.call("W1", "history", "--mine")
        self.assertIn(integrated["event_id"], [event["event_id"] for event in history])
        self.assertNotIn("session", [event["record"]["kind"] for event in history])
        for actor in ["W2", "R2"]:
            self.assertNotIn("INTEGRATED", str(self.call(actor, "todo", "--full")))
            self.call(actor, "show", integrated["id"], expected_exit=1)

        # Publication shares the integrated submission across owners in every view.
        self.session_change("advance", "--submission", integrated["id"])
        for actor in ["W2", "R2"]:
            compact = self.call(actor, "todo")["submissions"]
            self.assertEqual(compact, [{"id": integrated["id"], "actor": "W1", "pass": integrated["pass"]}])
            current, = self.call(actor, "todo", "--current")["submissions"]
            self.assertEqual(current["changes"], "INTEGRATED")
            submissions = self.call(actor, "todo", "--full")["submissions"]
            changes = {submission["id"]: submission["changes"] for submission in submissions}
            self.assertEqual(changes[integrated["id"]], "INTEGRATED")
            self.assertEqual(self.call(actor, "show", integrated["id"])["changes"], "INTEGRATED")

        # W2 can record a fix included in W1's publication without regaining project access.
        paused = self.call("W2", "todo")
        self.assertEqual(paused["project_access"], "none")
        finding, = paused["findings"]
        fixed = self.on_pass("W2", "fix", finding["id"], "--expected-version", finding["version"],
                             "--evidence", "W1 integrated the guard", at=paused["pass"])
        self.assertEqual(fixed["status"], "PENDING_VERIFICATION")
        for actor in ["W1", "R1", "R2"]:
            self.assertNotIn("W2_PRIVATE", str(self.call(actor, "todo", "--full")))
            self.call(actor, "show", private["id"], expected_exit=1)

    def test_writer_inputs_track_required_check_names_without_root_evidence(self):
        """Only writer input views receive check names. Publication and recovery both replace the list."""
        self.begin_build()
        self.record_check()

        def assert_inputs(names, access):
            """Keep evidence private even when the writer is authorized to run the checks."""
            for view in ("--current", "--full"):
                writer = self.call("W1", "todo", view)
                self.assertEqual(writer["project_access"], access)
                self.assertEqual(writer["required_checks"], names)
                self.assertNotIn("checks", writer)
                self.assertNotIn("20 tests passed", str(writer))
                reviewer = self.call("R1", "todo", view)
                self.assertNotIn("required_checks", reviewer)
                self.assertNotIn("20 tests passed", str(reviewer))

        assert_inputs(["unit"], "none")
        self.assertNotIn("required_checks", self.call("W1", "todo"))
        self.assertNotIn("required_checks", self.call("W1", "status"))
        self.report_and_validate(self.find())
        self.session_change("switch", "W1")
        assert_inputs(["unit"], "write")

        draft = self.submit()
        self.session_change("advance", "--submission", draft["id"], "--constraints", "Static only", "--check", "lint", "--check", "types")
        assert_inputs(["lint", "types"], "none")
        self.session_change("recover", "--reason", "Changed inputs", "--constraints", "Offline", "--check", "smoke")
        assert_inputs(["smoke"], "none")

    def test_writer_handoff_fences_old_passes_and_refreshes_constraints(self):
        self.begin_two_writer_build()
        self.validate_initial_reviews()
        first = self.session_change("switch", "W1")

        # W1 first loses access, then regains it on a different pass. Neither state permits a stale submission.
        self.session_change("switch", "W2")
        self.assert_active_writer("W2")
        self.assertIn("wait for root switch", self.submit(at=first["pass"], expected_exit=1))
        self.session_change("switch", "W1")
        self.assertIn("use the current pass", self.submit(at=first["pass"], expected_exit=1))

        # The new checkpoint replaces every pass and carries the new constraints into each full view.
        draft = self.submit()
        before = {a["actor"]: a["pass"] for a in self.root("todo")["assignments"]}
        self.session_change("advance", "--submission", draft["id"], "--constraints", "Offline only, include GET", "--check", "unit")
        self.assert_active_writer(None)
        for actor in ("W1", "W2", "R1", "R2"):
            compact = self.call(actor, "todo")
            self.assertNotIn("constraints", compact)
            self.assertNotIn("Offline only, include GET", str(compact))
            resumed = self.call(actor, "todo", "--full")
            self.assertEqual((resumed["checkpoint"], resumed["phase"]), ("C2", "REVIEW"))
            self.assertNotEqual(resumed["pass"], before[actor])
            self.assertEqual(resumed["constraints"], "Offline only, include GET")
            if resumed["role"] == "reviewer":
                self.assertEqual(resumed["assignment_phase"], "review")
                self.assertEqual(resumed["project_access"], "read")
            else:
                self.assertEqual(resumed["project_access"], "none")
        self.assertIn("missing validated report", self.session_change("switch", "W2", expected_exit=1))



    # ------------------------------
    # Transactions and competing writes
    # ------------------------------

    def test_init_stamps_only_a_blank_database(self):
        """A read cannot initialize an empty file. Successful init stamps it once."""
        self.database.touch()
        self.assertIn("schema version", self.root("status", expected_exit=1))
        self.assertEqual(self.database.read_bytes(), b"")
        self.initialize()
        with closing(sqlite3.connect(self.database)) as db:
            version, = db.execute("PRAGMA user_version").fetchone()
        self.assertGreater(version, 1, "version 1 lacks low effort publication history")
        self.assertEqual(self.root("status")["checkpoint"], "C1")
        self.assertIn("already initialized", self.root("init", "--mode", "review", "--brief", "Retry", "--constraints", "Offline",
                                                       "--check", "lint", expected_exit=1))

    def test_existing_database_requires_exactly_one_session_before_actor_lookup(self):
        """Even init must reject damaged storage without disclosing or adopting its contents."""
        self.begin_build()
        session = self.root("todo", "--full")
        init = ("init", "--mode", "review", "--brief", "Retry", "--constraints", "Offline", "--check", "lint")

        def assert_rejected(damage):
            """Unknown actors must get the same storage error as root, before any changes."""
            before = self.database.read_bytes()
            for actor, args in (("root", ("status",)), ("unknown", ("todo",)), ("root", init)):
                with self.subTest(damage=damage, actor=actor, command=args[0]):
                    error = self.call(actor, *args, expected_exit=1)
                    self.assertIn("exactly one session", error)
                    self.assertNotIn("SECRET", error)
                    self.assertEqual(self.database.read_bytes(), before)

        with closing(sqlite3.connect(self.database)) as db:
            # Duplicate a valid session under a second, matching row ID.
            data, = db.execute("SELECT data FROM records WHERE id=?", (session["id"],)).fetchone()
            duplicate = dict(json.loads(data), id="SECRET")
            db.execute("INSERT INTO records VALUES (?,?)", (duplicate["id"], json.dumps(duplicate)))
            db.commit()
            assert_rejected("duplicate session")

            # Remove both sessions, then leave only history, then only the stamped schema.
            db.execute("DELETE FROM records WHERE id IN (?,?)", (session["id"], duplicate["id"]))
            db.commit()
            assert_rejected("missing session")
            db.execute("DELETE FROM records")
            db.commit()
            assert_rejected("history only")
            db.execute("DELETE FROM events")
            db.commit()
            assert_rejected("schema only")

    def test_incompatible_databases_fail_before_decoding_or_writing(self):
        """Legacy, older and newer databases must survive reads, writes, recovery and reinitialization unchanged."""
        self.initialize()
        with closing(sqlite3.connect(self.database)) as db:
            expected, = db.execute("PRAGMA user_version").fetchone()
            # Decoding these records first would mask the compatibility error.
            db.execute("UPDATE records SET data='invalid JSON'")
            db.commit()

        commands = (
            ("todo", "--current"),
            ("check", "unit", "--evidence", "Passed", "--expected-version", 1),
            ("recover", "--reason", "Restored", "--expected-version", 1),
            ("init", "--mode", "review", "--brief", "Retry", "--constraints", "Offline", "--check", "lint"),
        )
        # Always exercise version 1, even if the current version regresses or advances past 2.
        for actual in sorted({-1, 0, 1, expected - 1, expected + 1}):
            with closing(sqlite3.connect(self.database)) as db:
                db.execute(f"PRAGMA user_version = {actual}")
            before = self.database.read_bytes()
            for command in commands:
                with self.subTest(version=actual, command=command[0]):
                    error = self.root(*command, expected_exit=1)
                    self.assertIn(f"schema version {actual}, expected {expected}", error)
                    self.assertIn("fresh directory", error)
                    self.assertEqual(self.database.read_bytes(), before)

    def test_stored_models_round_trip_all_kinds_and_snapshots(self):
        """Create every record kind, including a STOP snapshot with a nested finding decision."""
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        self.publish()
        current = self.root("show", finding["id"])
        self.root("block", finding["id"], "--missing", "Trace", "--resume", "Trace available", "--expected-version", current["version"])
        self.session_change("stop", "--reason", "Missing trace")

        # Compare with actual SQLite payloads to catch omitted nulls, injected defaults and pass aliases.
        with closing(sqlite3.connect(self.database)) as db:
            records = [row[0] for row in db.execute("SELECT data FROM records")]
            events = [row[0] for row in db.execute("SELECT data FROM events")]
        kinds = {json.loads(data)["kind"] for data in records}
        self.assertEqual(kinds, {"session", "assignment", "pass", "submission", "report", "finding", "notice"})
        for data in records:
            self.assertEqual(Record.from_json(data).to_json(), data)
        for data in events:
            self.assertEqual(Event.from_json(data).to_json(), data)

    def test_bad_record_and_event_shapes_fail_on_read_and_write(self):
        """Reject undeclared fields and malformed snapshots without echoing private data or writing either row."""
        self.begin_build()
        finding = self.find()
        event = self.root("show", finding["event_id"])
        record = event["record"]
        before = self.root("export")
        for invalid in (
            dict(record, SECRET_KEY="SECRET"), dict(record, version=True), dict(record, decision={"actor": "SECRET"}),
            {key: value for key, value in record.items() if key != "impact"},
        ):
            with self.assertRaises(ValueError) as error:
                Record.from_json(json.dumps(invalid))
            self.assertNotIn("SECRET", str(error.exception))
            with self.assertRaises(ValueError) as error:
                with ReviewStore.open(self.session, "find", writing=True) as store:
                    store.save_record(invalid, actor="R1", command="find", event_id="new", finding_id=record["id"], **{"pass": event["pass"]})
            self.assertNotIn("SECRET", str(error.exception))

        # Check event fields separately so a valid snapshot cannot conceal a malformed event.
        details = {"pass": event["pass"], "finding_id": record["id"]}
        for invalid in (
            dict(details, SECRET_KEY="SECRET"), dict(details, finding_id="other"),
            dict(details, evidence=False), dict(details, **{"pass": None}),
        ):
            with self.assertRaises(ValueError) as error:
                Event.from_json(json.dumps(dict(actor="R1", command="find", event_id="new", record=record, **invalid)))
            self.assertNotIn("SECRET", str(error.exception))
            with self.assertRaises(ValueError) as error:
                with ReviewStore.open(self.session, "find", writing=True) as store:
                    store.save_record(record, actor="R1", command="find", event_id="new", **invalid)
            self.assertNotIn("SECRET", str(error.exception))
        self.assertEqual(self.root("export"), before)

    def test_encoding_rechecks_nested_models_and_mutable_collections(self):
        """Frozen dataclasses still allow construction with incorrect types and mutation of contained dictionaries."""
        self.initialize()
        stored, = self.root("export")["events"]
        event = Event.from_dict(stored)
        with self.assertRaisesRegex(ValueError, "Session.version"):
            replace(event, record=replace(event.record, version=True)).to_json()
        for flag in ("low_effort", "has_published"):
            with self.assertRaisesRegex(ValueError, f"Session.{flag}"):
                replace(event.record, **{flag: 1}).to_json()
        event.record.checks["unit"] = {"unrecognized": "payload"}
        with self.assertRaisesRegex(ValueError, "Session.checks"):
            event.record.to_json()

    def test_invalid_utf8_in_hidden_text_is_redacted_before_json_decoding(self):
        """Exercise snapshot loading, initial reviewer replay and direct event lookup with malformed SQLite TEXT."""
        self.begin_build()
        reviewer_pass = self.assignment("R1")["pass"]
        hidden = self.session_change("root-find", "--owner", "W1", *critique(evidence="PRIVATE"))
        for table, key in (("records", hidden["id"]), ("events", hidden["event_id"])):
            with closing(sqlite3.connect(self.database)) as db:
                # CAST forces SQLite to expose the invalid bytes as TEXT rather than a BLOB.
                original, = db.execute(f"SELECT data FROM {table} WHERE id=?", (key,)).fetchone()
                corrupt = f"PRIVATE {key}".encode() + b"\xff"
                db.execute(f"UPDATE {table} SET data=CAST(? AS TEXT) WHERE id=?", (corrupt, key))
                db.commit()

                requests = [("R1", "status"), ("R1", "find", "--pass", reviewer_pass, *critique())]
                if table == "events":
                    requests.append(("root", "show", key))
                before = self.database.read_bytes()
                for request in requests:
                    with self.subTest(table=table, request=request):
                        error = self.call(*request, expected_exit=1)
                        self.assertIn("UTF-8", error)
                        self.assertNotIn("PRIVATE", error)
                        self.assertNotIn(key, error)
                        self.assertEqual(self.database.read_bytes(), before)

                # Restore the row so corruption in one table cannot mask the other path.
                db.execute(f"UPDATE {table} SET data=? WHERE id=?", (original, key))
                db.commit()

    def create_critique_events(self):
        """Return receipts for a new finding and an observation with independent evidence."""
        self.begin_build()
        self.report_and_validate(self.find())
        # Publication moves R1 out of initial isolation so it can OBSERVE as well as FIND.
        self.publish()
        finding = self.find()
        observed = self.on_pass("R1", "observe", finding["id"], "--expected-version", finding["version"], *critique(evidence="PRIVATE"))
        return finding, observed

    def test_critique_events_require_a_nonblank_pass_on_lookup_and_replay(self):
        """Corrupt each critique in turn so direct reads and report preparation exercise the same validation."""
        finding, observed = self.create_critique_events()
        with closing(sqlite3.connect(self.database)) as db:
            for receipt in (finding, observed):
                key = receipt["event_id"]
                event = self.root("show", key)
                missing = event.copy()
                del missing["pass"]
                for invalid in (missing, {**event, "pass": "  "}):
                    db.execute("UPDATE events SET data=? WHERE id=?", (json.dumps(invalid), key))
                    db.commit()
                    before = self.database.read_bytes()
                    for request in (("root", "show", key), ("R1", "todo", "--current")):
                        with self.subTest(command=event["command"], missing="pass" not in invalid, request=request):
                            error = self.call(*request, expected_exit=1)
                            self.assertIn("pass", error)
                            self.assertNotIn(key, error)
                            self.assertNotIn("PRIVATE", error)
                            self.assertEqual(self.database.read_bytes(), before)
                # Restore each event so an earlier failure cannot mask the next one during replay.
                db.execute("UPDATE events SET data=? WHERE id=?", (json.dumps(event), key))
                db.commit()

    def test_critique_events_require_finding_snapshots_and_complete_details(self):
        """FIND carries critique in its snapshot. OBSERVE must supply its own details even on a valid finding."""
        finding, observed = self.create_critique_events()
        session = self.root("todo", "--full")["id"]
        for receipt in (finding, observed):
            event = self.root("show", receipt["event_id"])
            model = Event.from_dict(event)
            self.assertEqual(json.loads(model.to_json()), event)
            with self.assertRaisesRegex(ValueError, "finding snapshot"):
                Event.from_dict(dict(event, record=self.root("show", session), finding_id=session))

            # Missing identifiers must fail even when the remaining snapshot is complete.
            with self.assertRaisesRegex(ValueError, "finding"):
                Event.from_dict({key: value for key, value in event.items() if key != "finding_id"})
            if event["command"] == "find":
                with self.assertRaisesRegex(ValueError, "pass"):
                    replace(model, pass_id="different").to_json()
            for field in ("assignment", "checkpoint", "severity", "location", "evidence", "impact", "action", "check"):
                with self.subTest(command=event["command"], field=field):
                    if event["command"] == "find":
                        invalid = replace(model, record=replace(model.record, **{field: " "}))
                    else:
                        invalid = replace(model, **{field: " "})
                    with self.assertRaisesRegex(ValueError, field):
                        invalid.to_json()

    def test_incomplete_observation_blocks_lookup_replay_and_reporting(self):
        """A missing observation detail cannot be recovered from the finding's original critique."""
        finding, observed = self.create_critique_events()
        key = observed["event_id"]
        event = self.root("show", key)
        report = ("R1", *REPORT, "--pass", event["pass"], "--critique", finding["event_id"], "--critique", key)
        with closing(sqlite3.connect(self.database)) as db:
            for field in ("evidence", "assignment", "action"):
                invalid = {name: value for name, value in event.items() if name != field}
                db.execute("UPDATE events SET data=? WHERE id=?", (json.dumps(invalid), key))
                db.commit()
                before = self.database.read_bytes()
                for request in (("root", "show", key), ("R1", "todo", "--current"), report):
                    with self.subTest(field=field, command=request[1]):
                        error = self.call(*request, expected_exit=1)
                        self.assertIn(field, error)
                        self.assertNotIn("PRIVATE", error)
                        self.assertNotIn(key, error)
                        self.assertEqual(self.database.read_bytes(), before)

    def test_event_reads_reject_corrupt_snapshots_and_row_ids(self):
        """Direct lookup and replay validate the same event. Ordinary root polls leave history unread."""
        self.initialize()
        event, = self.root("export")["events"]
        for invalid in (dict(event, event_id="SECRET"), dict(event, record=dict(event["record"], checks={"SECRET": False}))):
            with closing(sqlite3.connect(self.database)) as db:
                db.execute("UPDATE events SET data=?", (json.dumps(invalid),))
                db.commit()
            self.assertEqual(self.root("status")["checkpoint"], "C1")
            for command in (("show", event["event_id"]), ("export",)):
                error = self.root(*command, expected_exit=1)
                self.assertNotIn("SECRET", error)
                self.assertRegex(error, "event ID|Session.checks")

        with closing(sqlite3.connect(self.database)) as db:
            db.execute("UPDATE records SET id='SECRET'")
            db.commit()
        error = self.root("status", expected_exit=1)
        self.assertIn("record ID", error)
        self.assertNotIn("SECRET", error)

    def test_failed_event_insert_rolls_back_record_replacement(self):
        """Force a duplicate event ID after the record write and verify both tables remain unchanged."""
        self.initialize()
        before = self.root("export")
        event, = before["events"]
        replacement = dict(event["record"], version=2, brief="Changed")
        with self.assertRaises(sqlite3.IntegrityError):
            with ReviewStore.open(self.session, "check", writing=True) as store:
                store.save_record(replacement, actor="root", command="check", event_id=event["event_id"])
        self.assertEqual(self.root("export"), before)

    def test_interruption_before_commit_rolls_back_every_record(self):
        self.begin_build()
        before = self.root("export")

        # Kill the child at SQLite's COMMIT boundary, after writing the finding and event.
        interrupt = dedent(f"""
            import os
            import runpy
            import sqlite3
            import sys
            from pathlib import Path

            def exit_on_commit(sql):
                if sql == "COMMIT":
                    os._exit({INTERRUPTED_AT_COMMIT})

            connect = sqlite3.connect
            def trace_connection(*args, **kwargs):
                db = connect(*args, **kwargs)
                db.set_trace_callback(exit_on_commit)
                return db

            sqlite3.connect = trace_connection
            sys.argv = sys.argv[1:]
            sys.path.insert(0, str(Path(sys.argv[0]).parent))
            runpy.run_path(sys.argv[0], run_name="__main__")
        """)
        command = self.command("R1", "find", *critique(), "--pass", self.assignment("R1")["pass"])
        # Insert the trace hook between "python -B" and the original script path.
        command[2:2] = ["-c", interrupt]
        result = subprocess.run(command, timeout=PROCESS_TIMEOUT_SECONDS, capture_output=True)

        # The exit code proves the hook ran. Check rollback of records and events before retrying.
        self.assertEqual(result.returncode, INTERRUPTED_AT_COMMIT, result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(self.root("export"), before)
        self.find()

    def test_lock_timeout_and_lost_reply(self):
        """A lock timeout leaves no finding. Recover the successful retry from history after losing its reply."""
        self.begin_build()
        current_pass = self.assignment("R1")["pass"]
        request = ("find", *critique(), "--pass", current_pass)
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("BEGIN IMMEDIATE")
            self.assertIn("locked", self.call("R1", *request, expected_exit=1))
        self.assertFalse(self.root("todo")["findings"])

        # Retry after the lock timeout, then simulate losing the successful reply.
        subprocess.run(self.command("R1", *request), stdout=subprocess.DEVNULL, check=True, timeout=PROCESS_TIMEOUT_SECONDS)

        # Recover the single committed event as report evidence without sending a duplicate request.
        history = self.call("R1", "history", "--mine")
        recovered, = [event for event in history if event["command"] == "find" and event["pass"] == current_pass]
        self.assertEqual(recovered["finding_id"], recovered["record"]["id"])
        todo = self.call("R1", "todo")
        report, = [action for action in todo["actions"] if action["command"] == "report"]
        self.assertEqual(report["critique"], [recovered["event_id"]])
        self.assertEqual([item["id"] for item in todo["findings"]], [recovered["finding_id"]])
        self.report_and_validate(recovered)

    def race(self, first_command, second_command):
        """Return the winning receipt only if the competing write lost a version conflict."""
        def stop_unfinished(child):
            """Kill any unfinished writer, then drain its pipes and reap it before the database disappears."""
            if child.returncode is None:
                child.kill()
                child.communicate()

        # Register each writer immediately in case the next launch or either wait fails.
        children = []
        with ExitStack() as cleanup:
            for command in (first_command, second_command):
                child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                cleanup.callback(stop_unfinished, child)
                children.append(child)
            results = [child.communicate(timeout=PROCESS_TIMEOUT_SECONDS) for child in children]

        exit_codes = [child.returncode for child in children]
        self.assertCountEqual(exit_codes, [0, 1], results)

        # Authorization, storage and other workflow failures also return 1.
        output, error = results[exit_codes.index(1)]
        self.assertEqual(output, "")
        self.assertEqual(error, "review: version conflict, reread and reassess\n")
        receipt, warnings = results[exit_codes.index(0)]
        self.assertEqual(warnings, "")
        return json.loads(receipt)

    def test_race_cleans_up_after_partial_launch(self):
        """The first writer may still be running when the second launch fails."""
        child = Mock(returncode=None)
        with patch.object(subprocess, "Popen", side_effect=[child, OSError("launch failed")]):
            with self.assertRaisesRegex(OSError, "launch failed"):
                self.race(["first"], ["second"])
        child.kill.assert_called_once_with()
        child.communicate.assert_called_once_with()

    def test_race_cleans_up_both_writers_after_timeout(self):
        """A timeout waiting for the first writer must also stop the second and drain both pipes."""
        first, second = Mock(returncode=None), Mock(returncode=None)
        first.communicate.side_effect = [subprocess.TimeoutExpired("first", PROCESS_TIMEOUT_SECONDS), ("", "")]
        with patch.object(subprocess, "Popen", side_effect=[first, second]):
            with self.assertRaises(subprocess.TimeoutExpired):
                self.race(["first"], ["second"])
        for child in (first, second):
            child.kill.assert_called_once_with()
            child.communicate.assert_called_with()

    def test_competing_switches_select_one_writer_and_recovery_pauses_both(self):
        self.begin_two_writer_build()
        self.validate_initial_reviews()
        version = self.root("todo")["version"]
        winner = self.race(
            self.command("root", "switch", "W2", "--expected-version", version),
            self.command("root", "switch", "W1", "--expected-version", version),
        )
        self.assertIn(winner["actor"], {"W1", "W2"})
        self.assert_active_writer(winner["actor"])

        # Recovery replaces even the winning pass and leaves neither writer active.
        self.session_change("recover", "--reason", "Interrupted writer handoff")
        self.assert_active_writer(None)
        self.assertNotEqual(self.assignment(winner["actor"])["pass"], winner["pass"])

    def test_optimistic_version_race_and_competing_merges(self):
        self.begin_build()
        finding = self.find()
        self.report_and_validate(finding)
        self.publish()

        # Both decisions target version 2 after publication. Only one may advance it to 3.
        args = ("--pass", self.assignment("W1")["pass"], "--expected-version", 2, "--evidence", "New trace")
        self.race(self.command("W1", "fix", finding["id"], *args), self.command("W1", "defend", finding["id"], *args))
        self.assertEqual(self.root("show", finding["id"])["version"], 3)

        # Competing merges share a duplicate. Only the winning canonical finding should reach version 2.
        first, second, duplicate = (self.find()["id"] for _ in range(3))
        args = ("--expected-version", 1, "--other-version", 1, "--severity", "MAJOR", "--reason", "Same trace")
        self.race(self.command("root", "merge", first, duplicate, *args), self.command("root", "merge", second, duplicate, *args))
        versions = [self.root("show", target)["version"] for target in [first, second]]
        self.assertEqual(sorted(versions), [1, 2])



    # ------------------------------
    # Checkpoint changes and recovery
    # ------------------------------

    def assert_check_replacement(self, command, *options):
        """Change the required checks of a ready review and prove closure needs the new evidence."""
        self.initialize("review")
        self.assign("R1")
        finding = self.find()
        self.report_and_validate(finding)
        self.accept(finding)
        self.release()
        self.record_check()
        self.integrate()

        # Partial requests must leave the entire checkpoint intact, including recovery epoch and passes.
        before = self.root("export")
        for partial in (("--constraints", "Static only"), ("--check", "lint")):
            error = self.session_change(command, *options, *partial, expected_exit=1)
            self.assertIn("complete --check list", error)
            self.assertEqual(self.root("export"), before)

        reset = self.session_change(command, *options, "--constraints", "Static only", "--check", "lint", "--check", "types")
        self.assertEqual(reset["checks"], {"lint": None, "types": None})
        self.assertIsNone(reset["integration"])
        if command == "recover":
            self.epoch = reset["epoch"]
            self.session_change("reconcile", "--evidence", "Checked inputs")
        else:
            self.start()

        # Recovery preserves initial isolation. A fresh FIND supplies critique in either phase.
        fresh = self.find()
        self.report_and_validate(fresh)
        self.accept(fresh)
        self.accept(self.root("show", finding["id"]))
        self.release()

        # The last new check alone should now block integration.
        self.assertIn("unknown check", self.session_change("check", "unit", "--evidence", "Old result", expected_exit=1))
        self.session_change("check", "lint", "--evidence", "Clean")
        self.assertIn("run check types", self.integrate(expected_exit=1))
        self.assertIn("run check types", self.session_change("close", expected_exit=1))
        self.session_change("check", "types", "--evidence", "No errors")
        self.integrate()
        self.session_change("close")

    def test_advance_replaces_required_checks(self):
        self.assert_check_replacement("advance")

    def test_recover_replaces_required_checks(self):
        self.assert_check_replacement("recover", "--reason", "New instructions")

    def test_advance_rejects_delayed_block_without_creating_notice(self):
        self.initialize("review")
        self.assign("R1")
        finding = self.find()
        block = ("block", finding["id"], "--expected-version", finding["version"], "--missing", "Trace", "--resume", "Provide trace")
        self.report_and_validate(finding)
        self.session_change("advance", "--constraints", "Trace supplied", "--check", "unit")

        self.assertIn("version conflict", self.root(*block, expected_exit=1))
        self.assertFalse(self.root("todo")["notices"])
        self.assertEqual(self.root("show", finding["id"])["status"], "OPEN")

    def test_review_only_advance_requires_current_coverage_and_resets_gates(self):
        """Advance an integrated review, then require the released reviewer to restart and report before advancing again."""
        self.initialize("review")

        # Check both gaps separately, first an absent reviewer and then an unvalidated report.
        self.assertIn("assign reviewer for root", self.session_change("advance", expected_exit=1))
        self.assign("R1")
        finding = self.find()
        report = self.on_pass("R1", *REPORT, "--critique", finding["event_id"])
        self.assertIn("missing validated report", self.session_change("advance", expected_exit=1))
        self.root("validate", report["id"], "--expected-version", report["version"])
        self.accept(finding)
        released = self.release()
        self.record_check()
        self.integrate()

        # Advance from a fully integrated review. The released reviewer stays inactive at the new checkpoint.
        self.session_change("advance", "--constraints", "Static checks only", "--check", "unit")
        todo = self.root("todo", "--full")
        self.assertEqual((todo["checkpoint"], todo["phase"]), ("C2", "REVIEW"))
        self.assertIsNone(todo["checks"]["unit"])
        self.assertIsNone(todo["integration"])
        self.assertEqual(self.root("show", finding["id"])["status"], "PENDING_RECHECK")
        self.assertFalse(self.root("preflight")["ready"])
        self.assertIn("assignment ended", self.call("R1", "todo", expected_exit=1))

        # A START queued before advance must not grant access to the changed inputs.
        stale = self.root("start", "R1", "--expected-version", released["version"], expected_exit=1)
        self.assertIn("version conflict", stale)
        pending = self.root("show", released["id"])
        self.assertGreater(pending["version"], released["version"])
        self.assertFalse(pending["active"])
        self.assertEqual(pending["checkpoint"], "C1")
        self.assertEqual(pending["pass"], released["pass"])

        # A fresh report for the same owner cannot replace the released reviewer's own pass.
        self.assign("R2")
        self.report_and_validate(self.find("R2"), "R2")
        self.assertIn("missing current review for R1", self.session_change("advance", expected_exit=1))
        actions = self.root("todo")["actions"]
        self.assertIn(("start", "R1"), [(action["command"], action.get("name")) for action in actions])
        self.assertEqual(self.start()["constraints"], "Static checks only")
        self.assertIn("missing validated report", self.session_change("advance", expected_exit=1))
        self.report_and_validate(self.find())
        self.session_change("advance")
        self.assertEqual(self.assignment("R1")["checkpoint"], "C3")

    def test_start_before_disclosure_preserves_review_phase_on_recovery(self):
        """Both reports are validated, but only R1 moves out of isolation before recovery."""
        self.begin_build()
        self.assign("R2")
        for actor in ("R1", "R2"):
            self.report_and_validate(self.find(actor), actor)

        # Simulate disclosure by reading writer evidence after start, before publication.
        private = self.session_change("root-find", "--owner", "W1", *critique())
        marker = "Private writer explanation"
        self.on_pass("W1", "defend", private["id"], "--expected-version", private["version"], "--evidence", marker)
        self.assertNotIn(marker, str(self.call("R1", "todo", "--current")))
        started = self.start()
        self.assertIn(marker, str(self.call("R1", "todo", "--current")))

        # Recovery refreshes the exposed reviewer's pass without reissuing initial.
        self.epoch = self.session_change("recover", "--reason", "Interrupted before publication")["epoch"]
        self.session_change("reconcile", "--evidence", "Checked actual files")
        resumed = self.call("R1", "todo", "--current")
        self.assertNotEqual(resumed["pass"], started["pass"])
        self.assertEqual(resumed["assignment_phase"], "review")
        self.assertIn(marker, str(resumed))
        isolated = self.call("R2", "todo", "--current")
        self.assertEqual(isolated["assignment_phase"], "initial")
        self.assertNotIn(marker, str(isolated))

    def test_drift_restarts_released_and_initial_reviewers_without_publication_credit(self):
        """Recover from drift with one released reviewer and one awaiting an initial report decision."""
        self.begin_build()
        self.report_and_validate(self.find())
        self.publish()
        finding = self.find()
        self.report_and_validate(finding)
        self.accept(finding)

        # Leave one reviewer released and another awaiting a decision when the project changes.
        released = self.release()
        initial = self.assign("late")
        pending = self.find("late")
        report = self.on_pass("late", *REPORT, "--critique", pending["event_id"])
        self.record_check()

        # Recovery advances to C3 without carrying C2's publication, checks or pending report forward.
        constraints = "Offline only, include GET"
        recovered = self.session_change("recover", "--reason", "Project changed unexpectedly", "--constraints", constraints, "--check", "unit")
        self.epoch = recovered["epoch"]
        self.assertTrue(self.epoch)
        self.assertEqual((recovered["checkpoint"], recovered["phase"]), ("C3", "REVIEW"))
        self.assertEqual(self.root("status")["pending_reports"], 0)
        self.assertIsNone(recovered["submission"])
        self.assertIsNone(recovered["checks"]["unit"])
        self.assertEqual(self.root("show", finding["id"])["status"], "PENDING_RECHECK")
        root = self.root("todo")
        self.assertEqual(root["actions"], [{"command": "reconcile", "expected_version": root["version"]}])
        self.assertEqual(root["project_access"], "read")
        self.assertIn("publish a writer submission", self.root("preflight")["problems"])
        self.assert_active_writer(None)

        # Participants can read the new constraints but cannot access the project until reconciliation.
        for actor in ("R1", "late", "W1"):
            todo = self.call(actor, "todo", "--full")
            self.assertEqual(todo["project_access"], "none")
            self.assertFalse(todo["actions"])
            self.assertEqual(todo["constraints"], constraints)
            self.assertEqual(todo["scope"], "client.py")
            self.assertEqual(todo["assignment"]["constraints"], constraints)
            work_pass = self.call(actor, "show", todo["pass"])
            self.assertEqual(work_pass["constraints"], constraints)
        self.assertIn("reconcile", self.find(expected_exit=1))
        self.assertIn("reconcile", self.session_change("switch", "W1", expected_exit=1))
        self.session_change("reconcile", "--evidence", "Confirmed changes against current scope")

        # Reconciliation unlocks fresh passes only. The old report and pass stay superseded.
        self.assertIn("report superseded", self.root("validate", report["id"], "--expected-version", report["version"], expected_exit=1))
        self.assertIn("use the current pass", self.find("late", at=initial["pass"], expected_exit=1))
        self.assertNotIn(report["pass"], self.root("todo")["awaiting_report"])
        for previous in (released, initial):
            resumed = self.call(previous["actor"], "todo")
            self.assertNotEqual(resumed["pass"], previous["pass"])
            self.assertEqual(resumed["assignment_phase"], previous["phase"])
            self.assertEqual(resumed["project_access"], "read")
        self.assertNotIn(finding["id"], str(self.call("late", "todo", "--full")))
        # Old initial snapshots remain available on demand, outside the new pass.
        self.assertFalse(self.call("late", "todo", "--current")["findings"])
        for flags in [(), ("--full",)]:
            snapshot, = self.call("late", "todo", *flags)["findings"]
            self.assertEqual((snapshot["view"], snapshot["checkpoint"], snapshot["version"]), ("historical snapshot", "C2", 1))
        error = self.on_pass("late", "observe", pending["id"], "--expected-version", 1, *critique(), expected_exit=1)
        self.assertIn("use find", error)
        self.assertEqual(error, self.on_pass("late", "observe", "unknown", "--expected-version", 1, *critique(), expected_exit=1))

        # Rebuild coverage and publish again before recording fixes against the recovered project.
        self.assertIn("publish", self.on_pass("W1", "fix", pending["id"], "--expected-version", 2, "--evidence", "Stale publication", expected_exit=1))
        self.report_and_validate(self.find())
        self.report_and_validate(self.find("late"), "late")
        self.assertEqual(self.publish()["checkpoint"], "C4")

    def test_second_recovery_clears_previous_provenance(self):
        self.initialize("review")
        self.epoch = self.session_change("recover", "--reason", "First restore")["epoch"]
        self.session_change("reconcile", "--evidence", "First reconstruction")
        second = self.session_change("recover", "--reason", "Second restore")
        self.assertNotEqual(second["epoch"], self.epoch)
        self.assertIsNone(second["provenance"])
        self.assertNotIn("First reconstruction", str(self.root("todo", "--current")))
        self.assertIn("First reconstruction", str(self.root("export")["events"]))
        self.epoch = second["epoch"]
        self.session_change("reconcile", "--evidence", "Second reconstruction")
        self.assertEqual(self.root("todo", "--full")["provenance"], "Second reconstruction")

    def test_recovery_rejects_stale_assignment_retry(self):
        self.initialize("review")
        request = ("assign", "R1", "--role", "reviewer", "--scope", "client.py", "--expected-version", 1)
        self.root(*request)

        self.session_change("recover", "--reason", "Restored backup")
        self.assertIn("current recovery epoch", self.root(*request, expected_exit=1))
        self.epoch = self.root("todo")["epoch"]
        self.session_change("reconcile", "--evidence", "Checked restored state")
        self.assertIn("version conflict", self.root(*request, expected_exit=1))

    def test_lost_recovery_reply_is_visible_in_todo(self):
        self.initialize("review")
        request = ("recover", "--reason", "Restored backup", "--expected-version", 1)
        subprocess.run(self.command("root", *request), stdout=subprocess.DEVNULL, check=True, timeout=PROCESS_TIMEOUT_SECONDS)
        self.assertIn("current recovery epoch", self.root(*request, expected_exit=1))
        todo = self.root("todo")
        self.assertEqual((todo["checkpoint"], todo["recovery"]), ("C2", "PENDING"))
        self.epoch = todo["epoch"]
        self.session_change("reconcile", "--evidence", "Checked restored state")

    def test_backup_missing_a_committed_blocker(self):
        """Restore an older database and reconstruct the missing blocker from a saved receipt."""
        self.initialize("review")
        self.assign("R1")
        old_pass = self.assignment("R1")["pass"]

        # Back up before the blocker is committed, then restore over the live database. Keep the receipt outside it.
        backup = self.session / "backup"
        with closing(sqlite3.connect(self.database)) as source, closing(sqlite3.connect(backup)) as target:
            source.backup(target)
        blocker = self.on_pass("R1", "find", *critique("BLOCKER"))
        with closing(sqlite3.connect(backup)) as source, closing(sqlite3.connect(self.database)) as target:
            source.backup(target)
        self.assertNotIn(blocker["id"], str(self.root("export")))

        # The replacement pass alone is insufficient. Requests still omit the new epoch.
        self.session_change("recover", "--reason", "Restore from incomplete backup")
        new_pass = self.assignment("R1")["pass"]
        self.assertNotEqual(old_pass, new_pass)
        self.assertIn("current recovery epoch", self.find(at=new_pass, expected_exit=1))
        self.assertIn("current recovery epoch", self.session_change("close", expected_exit=1))

        # Even with the correct epoch, work and closure wait for reconciliation.
        self.epoch = self.root("todo")["epoch"]
        self.assertIn("reconcile", self.find(at=new_pass, expected_exit=1))
        self.assertIn("reconcile", self.integrate(expected_exit=1))
        self.assertIn("reconcile", self.session_change("close", expected_exit=1))

        # Reconciliation permits a new finding from the receipt. The pre-restore pass remains invalid.
        source = f"Public label F1 from receipt {blocker['id']}"
        self.session_change("reconcile", "--evidence", source + " confirmed by files and participant accounts")
        self.assertIn("use the current pass", self.find(at=old_pass, expected_exit=1))
        restored = self.on_pass("R1", "find", *critique("BLOCKER", source + " reports duplicate POST"))
        self.report_and_validate(restored)
        self.accept(restored)

        # The replacement has a new ID. Its evidence must still link the public label and original receipt after resolution.
        self.assertNotEqual(restored["id"], blocker["id"])
        self.assertIn(source, self.root("show", restored["id"])["evidence"])
        self.assertIn(source, self.root("todo", "--full")["provenance"])
        self.release()
        self.record_check()

        # After reconstructing and resolving the blocker, integration is the last gate.
        self.assertFalse(self.root("preflight")["ready"])
        self.integrate()
        self.assertTrue(self.root("preflight")["ready"])


if __name__ == "__main__":
    unittest.main()
