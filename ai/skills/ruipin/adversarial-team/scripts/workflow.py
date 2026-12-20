"""Assignment visibility, pass obligations and review decisions for a single transaction."""

import hashlib
import json
from typing import Optional
from uuid import uuid4

from schema import ReviewStore


RESOLVED = {"VERIFIED", "ACCEPTED"}
AWAITING_VERIFICATION = {"PENDING_VERIFICATION", "PENDING_RECHECK"}
ACCEPTABLE = {"OPEN", "DISPUTED", "PENDING_RECHECK"}
BLOCKABLE = {"OPEN", "DISPUTED", "DEFERRED"} | AWAITING_VERIFICATION
ROOT = "root"


def require(condition, message="record unavailable"):
    """Use one default error for both missing records and records outside the actor's view."""
    if not condition:
        raise ValueError(message)


def new_id() -> str:
    return str(uuid4())


def fields(source: dict, *names: str) -> dict:
    """Select required fields, preserving the requested order."""
    return {name: source[name] for name in names}


def new_record(kind: str, **values) -> dict:
    """Build an unsaved first version with a fresh ID."""
    return dict(kind=kind, id=new_id(), version=1, **values)


def revised(record: dict, **changes) -> dict:
    """Return an unsaved copy one version newer, even when only invalidating stale requests."""
    return {**record, **changes, "version": record["version"] + 1}


def expect_version(record: dict, version: Optional[int]):
    """Reject missing or stale versions before applying a change."""
    require(record["version"] == version, "version conflict, reread and reassess")


class Review:
    """Apply one command as one actor within the caller's transaction.

    Records hold current state. Events preserve every saved version in order.
    A pass pins an assignment to specific inputs, even after the session advances.
    """

    def __init__(self, store: ReviewStore, actor: str):
        """Require one session before looking up actors, except during first initialization."""
        self.store = store
        self.actor = actor

        self.records = store.load_records()
        # A missing session in existing storage must never let init adopt old records or history.
        sessions = self.of_kind("session")
        require(store.created_schema or len(sessions) == 1, "expected exactly one session, check the session database")
        self.session = sessions[0] if sessions else None
        self.assignment = None if actor == ROOT else self.assignment_for(actor)

    def of_kind(self, kind):
        """List records of one kind across actors in last-save order."""
        return [record for record in self.records.values() if record["kind"] == kind]

    def assignment_for(self, name):
        """Look up an actor's assignment, including paused and released assignments."""
        for record in self.of_kind("assignment"):
            if record["actor"] == name:
                return record
        raise ValueError("assignment unavailable")

    def get(self, kind: str, record_id: Optional[str]) -> dict:
        """Require an existing record of the given kind. Callers must enforce actor visibility."""
        record = self.records.get(record_id)
        require(record and record["kind"] == kind)
        return record

    def save(self, record: dict, command: str, **details) -> dict:
        """Persist the change, refresh in-memory state and return a receipt with IDs for citations."""
        ids = dict(event_id=new_id())
        if record["kind"] == "finding":
            ids["finding_id"] = record["id"]
        self.store.save_record(record, actor=self.actor, command=command, **ids, **details)

        # Later steps of the same command use the saved state, without receipt-only fields.
        # Match SQLite replacement order so a receipt and the next read agree on the latest finding.
        self.records.pop(record["id"], None)
        self.records[record["id"]] = record
        if record["kind"] == "assignment" and record["actor"] == self.actor:
            self.assignment = record
        if record["kind"] == "session":
            self.session = record
        return {**record, **ids}

    def update_session(self, command, **changes):
        """Advance the session version and return its event receipt."""
        return self.save(revised(self.session, **changes), command)



    # ------------------------------
    # Actor visibility and reads
    # ------------------------------

    @property
    def is_initial_reviewer(self) -> bool:
        return self.assignment is not None and self.assignment["phase"] == "initial"

    def visible_records(self) -> dict:
        """Return records keyed by ID, applying assignment scope and initial review isolation."""
        if self.actor == ROOT:
            return self.records

        visible = {self.assignment["id"]: self.assignment}
        for work_pass in self.of_kind("pass"):
            if work_pass["actor"] == self.actor:
                visible[work_pass["id"]] = work_pass

        if self.is_initial_reviewer:
            # Replay in order to recover the actor's last snapshot of each record.
            # Current rows could reveal a writer response or a root merge.
            for event in self.store.iter_events():
                if event["actor"] == self.actor:
                    snapshot = event["record"]
                    if snapshot["kind"] == "report":
                        # The reason can reveal other assessments or writer work.
                        current = self.get("report", snapshot["id"])
                        snapshot.update(fields(current, "status", "version"))
                    elif snapshot["kind"] == "finding":
                        snapshot["view"] = "historical snapshot"
                    visible[snapshot["id"]] = snapshot
            return visible

        # Reports and unpublished drafts stay with their author. Publication
        # shares the integrated draft across owners while findings stay scoped.
        for record_id, record in self.records.items():
            kind = record["kind"]
            if kind == "finding" and record["owner"] == self.assignment["owner"]:
                visible[record_id] = record
            elif kind in {"report", "submission"} and record["actor"] == self.actor:
                visible[record_id] = record
            elif kind == "submission" and record_id == self.session["submission"]:
                visible[record_id] = record
        return visible

    def project_access(self):
        """Guide cooperative participants. The CLI controls records, never filesystem access."""
        if self.session["status"] != "ACTIVE":
            return "none"
        reviewing = self.session["phase"] == "REVIEW"
        if self.actor == ROOT:
            return "read" if reviewing else "none"
        if self.session["recovery"] == "PENDING" or not self.assignment["active"]:
            return "none"
        if self.assignment["role"] == "writer":
            return "none" if reviewing else "write"
        pass_id = self.assignment["pass"]
        if not reviewing or self.report_for(self.get("pass", pass_id)):
            return "none"
        if self.has_rejection(pass_id):
            return "read_if_authorized_by_root"
        return "read"

    def routing(self):
        """Collect session and assignment state that determines this actor's access."""
        summary = fields(self.session, "status", "epoch", "phase", "checkpoint", "recovery")
        summary["project_access"] = self.project_access()
        if self.assignment:
            summary.update(fields(self.assignment, "pass", "active"), assignment_phase=self.assignment["phase"])

        return summary

    def status(self, visible):
        """Add a change token and counts to routing for polls and current views."""
        summary = self.routing()
        summary["revision"] = self.revision(visible, summary)
        # Initial reviewers see historical snapshots, so cannot count live findings.
        if not self.is_initial_reviewer:
            summary["unresolved_findings"] = sum(
                record["kind"] == "finding" and record["status"] not in RESOLVED | {"MERGED"}
                for record in visible.values()
            )
        if self.actor == ROOT:
            summary["version"] = self.session["version"]
            summary["due_notices"] = sum(notice["status"] == "DUE" for notice in self.of_kind("notice"))
            summary["pending_reports"] = sum(
                report["status"] == "SUBMITTED" and report["checkpoint"] == summary["checkpoint"]
                for report in self.of_kind("report")
            )

        return summary

    def revision_context(self, visible, routing):
        """Bind finding cursors to this actor's routing, other visible records and published inputs."""
        versions = sorted((key, record["version"]) for key, record in visible.items() if record["kind"] != "finding")
        drafts = [self.session[key] for key in ("candidate", "submission") if self.session[key] in visible]
        return hashlib.sha256(json.dumps([self.actor, routing, versions, drafts], sort_keys=True).encode())

    @staticmethod
    def cursor(context, finding):
        """Each finding save has a unique ID/version pair within a session and recovery epoch."""
        digest = context.copy()
        if finding:
            digest.update(json.dumps([finding["id"], finding["version"]]).encode())
        return digest.hexdigest()

    def revision(self, visible, routing=None):
        """Every finding change appends a unique version in save order. Hidden writes leave this cursor unchanged."""
        if routing is None:
            routing = self.routing()
        latest = next((record for record in reversed(visible.values()) if record["kind"] == "finding"), None)
        return self.cursor(self.revision_context(visible, routing), latest)

    def finding_changes(self, visible, since):
        """Replay only visible finding saves after a recognized cursor. Never patch across a context change."""
        routing = self.routing()
        context = self.revision_context(visible, routing)
        # The empty cursor covers the first finding. Recomputing old cursors with today's
        # context makes any change to a pass, access or other non-finding input fail closed.
        matched = since == self.cursor(context, None)
        changed = set()
        for event in self.store.iter_events():
            record = event["record"]
            if record["kind"] != "finding" or record["id"] not in visible:
                continue
            if self.is_initial_reviewer and event["actor"] != self.actor:
                continue
            if matched:
                changed.add(record["id"])
            elif since == self.cursor(context, record):
                matched = True

        if not matched:
            return dict(refresh_required=True)

        # Select from the same projection so command hints and recurrence summaries stay in sync.
        current = self.todo(visible, full=False, current=True)
        updates = [finding for finding in current["findings"] if finding["id"] in changed]
        removed = sorted(changed.difference(finding["id"] for finding in updates))
        return dict(refresh_required=False, revision=current["revision"], changed=updates, removed=removed)

    def todo(self, visible, full, current):
        """Derive actions from all visible records before trimming the requested view."""
        result = self.status(visible) if current else self.routing()
        result.update(actions=[], waiting_for=[], closure_blockers=[])
        for kind, group in (("pass", "passes"), ("finding", "findings"), ("report", "reports"), ("submission", "submissions")):
            result[group] = [record for record in visible.values() if record["kind"] == kind]

        # Pending passes need either a report from the reviewer or a decision from root.
        # Rejection puts a pass back in awaiting_report until the reviewer submits a correction.
        pending = [
            work_pass for work_pass in result["passes"]
            if self.report_required(work_pass) and not self.validated(work_pass)
        ]
        result["awaiting_report"] = [work_pass["id"] for work_pass in pending if not self.report_for(work_pass)]

        # Recovery suspends ordinary actions even while the session remains ACTIVE.
        can_resume = result["status"] == "ACTIVE" and result["recovery"] != "PENDING"
        if self.actor == ROOT:
            self.root_todo(result, pending, can_resume, full, current)
        else:
            self.participant_todo(result, pending, can_resume, include_inputs=full or current)

        # Even the ID of a published submission is hidden during initial assessment.
        if not self.is_initial_reviewer:
            result["submission"] = self.session["submission"]
        if current:
            self.keep_current(result)
        elif not full:
            self.compact(result, pending)
        return result

    def root_todo(self, todo, pending, can_resume, full, current):
        """Add session-wide obligations and root's next actions to the response."""
        todo.update(fields(self.session, "id", "version", "mode"))
        todo.update(assignments=self.of_kind("assignment"), notices=self.of_kind("notice"), closure_blockers=self.problems())
        if can_resume:
            self.root_tasks(todo, pending)
        elif todo["status"] == "ACTIVE":
            todo["actions"].append(dict(command="reconcile", expected_version=todo["version"]))

        # STOP still permits delivery, even when it interrupted recovery.
        if can_resume or todo["status"] == "STOPPED":
            for notice in todo["notices"]:
                if notice["status"] == "DUE":
                    todo["actions"].append(dict(command="deliver", id=notice["id"], expected_version=notice["version"]))

        # Delivery can change the live blockers. Keep the original STOP snapshot separately.
        if full or current:
            todo.update(self.session, problems=todo["closure_blockers"])
            if full and todo["status"] == "STOPPED":
                todo["problems_at_stop"] = self.session["problems"]

    def participant_todo(self, todo, pending, can_resume, *, include_inputs):
        """Add assignment details and the participant's actions or recovery wait."""
        todo.update(fields(self.assignment, "actor", "role", "owner", "id", "version"))
        if can_resume:
            self.participant_tasks(todo, pending)
        elif todo["status"] == "ACTIVE":
            todo["waiting_for"].append("root reconciliation")

        if include_inputs:
            todo.update(fields(self.assignment, "scope", "parent", "constraints"), brief=self.session["brief"], assignment=self.assignment)
            if self.assignment["role"] == "writer":
                # Share checkpoint requirements without exposing root's evidence.
                todo["required_checks"] = list(self.session["checks"])

    @staticmethod
    def current_finding(finding, commands):
        """Add command hints to a response copy, keeping resolved findings short for recurrence checks."""
        if finding["status"] in RESOLVED:
            finding = fields(finding, "id", "version", "owner", "status", "severity", "location", "impact", "action")
        return dict(finding, commands=commands) if commands else finding

    def keep_current(self, todo):
        """Trim authorized records to current work, keeping resolutions for recurrence."""
        def inherit_constraints(record):
            """Omit matching constraints from the response copy and keep older constraints explicit."""
            if record["constraints"] != todo["constraints"]:
                return record
            return {key: value for key, value in record.items() if key != "constraints"}

        if self.actor == ROOT:
            todo["assignments"] = [inherit_constraints(assignment) for assignment in todo["assignments"]]
            pass_ids = {assignment["pass"] for assignment in todo["assignments"] if assignment["checkpoint"] == todo["checkpoint"]}
            todo["notices"] = [notice for notice in todo["notices"] if notice["status"] == "DUE"]
            todo.pop("problems")  # Current blockers already appear under closure_blockers.
            todo.pop("outstanding", None)  # STOP snapshot duplicates current findings.
        else:
            todo.pop("assignment")  # Participant assignment fields already appear at top level.
            pass_ids = {todo["pass"]}

        todo["passes"] = [inherit_constraints(work_pass) for work_pass in todo["passes"] if work_pass["id"] in pass_ids]

        # Rowid order (event replay for initial reviewers) puts the latest correction last, so it wins per pass.
        latest = {report["pass"]: report for report in todo["reports"] if report["pass"] in pass_ids}
        todo["reports"] = [
            report if report["status"] == "REJECTED" else fields(report, "id", "version", "actor", "pass", "status")
            for report in latest.values()
        ]

        draft_ids = {todo.get("submission"), self.session["candidate"]}
        todo["submissions"] = [draft for draft in todo["submissions"] if draft["id"] in draft_ids]

        if self.is_initial_reviewer:
            # Older snapshots are historical, never live evidence about this pass.
            todo["findings"] = [finding for finding in todo["findings"] if finding["pass"] in pass_ids]
        else:
            # Group finding actions by target without repeating IDs, pass or versions.
            commands = {finding["id"]: [] for finding in todo["findings"] if finding["status"] != "MERGED"}
            other_actions = []
            for action in todo["actions"]:
                if action.get("id") in commands:
                    commands[action["id"]].append(action["command"])
                else:
                    other_actions.append(action)
            todo["actions"] = other_actions
            todo["findings"] = [
                self.current_finding(finding, commands[finding["id"]]) for finding in todo["findings"] if finding["id"] in commands
            ]

    def compact(self, todo, pending):
        """Keep routing information and work still in play. Use show for prose and evidence."""
        todo["passes"] = [fields(work_pass, "id", "actor", "checkpoint") for work_pass in pending]
        finding_fields = ["id", "version", "owner", "status", "severity", "location"]
        if self.is_initial_reviewer:
            finding_fields.extend(["checkpoint", "view"])
        todo["findings"] = [
            fields(finding, *finding_fields)
            for finding in todo["findings"]
            if finding["status"] not in RESOLVED | {"MERGED"}
        ]

        # Keep rejected reports while their pass still needs correction or validation.
        pending_ids = {work_pass["id"] for work_pass in pending}
        todo["reports"] = [
            fields(report, "id", "version", "actor", "pass", "status")
            for report in todo["reports"]
            if report["pass"] in pending_ids
        ]
        todo["submissions"] = [
            fields(draft, "id", "actor", "pass")
            for draft in todo["submissions"]
            if draft["id"] == todo.get("submission") or draft["id"] == self.session["candidate"]
        ]
        if self.actor == ROOT:
            todo["assignments"] = [
                fields(assignment, "actor", "id", "version", "role", "owner", "phase", "active", "checkpoint", "pass")
                for assignment in todo["assignments"]
            ]
            todo["notices"] = [
                fields(notice, "id", "version", "finding")
                for notice in todo["notices"]
                if notice["status"] == "DUE"
            ]

    def root_tasks(self, todo, pending):
        """Append root's actions and waits in phase order, ending with closure in REVIEW."""
        actions = todo["actions"]
        waits = todo["waiting_for"]
        session_version = todo["version"]

        self.coverage_tasks(todo, pending)

        # In either phase, root can reopen a resolution before blocking it for missing information.
        for finding in todo["findings"]:
            if finding["status"] in BLOCKABLE:
                actions.append(dict(command="block", id=finding["id"], expected_version=finding["version"]))
            elif finding["status"] in RESOLVED:
                actions.append(dict(command="reopen", id=finding["id"], expected_version=finding["version"]))

        if todo["phase"] == "WRITE":
            return

        # A submitted report transfers the next step to root.
        for work_pass in pending:
            report = self.report_for(work_pass)
            if report:
                for command in ("validate", "reject"):
                    actions.append(dict(command=command, id=report["id"], expected_version=report["version"]))
            else:
                waits.append(f"{work_pass['actor']} report for pass {work_pass['id']}")

        for name, evidence in self.session["checks"].items():
            if not evidence:
                actions.append(dict(command="check", name=name, expected_version=session_version))

        # A finding can need a participant response while root can also act on it.
        for finding in todo["findings"]:
            status = finding["status"]
            if status in RESOLVED | {"MERGED"}:
                continue
            target = dict(id=finding["id"], expected_version=finding["version"])
            if status in ACCEPTABLE:
                actions.append(dict(command="accept", session_version=session_version, **target))
            if status in {"DISPUTED", "DEFERRED", "BLOCKED"}:
                actions.append(dict(command="reopen", **target))
            if status == "OPEN" and finding["owner"] != ROOT:
                waits.append(f"{finding['owner']} response to {finding['id']}")
            if status in AWAITING_VERIFICATION:
                waits.append(f"verification of {finding['id']} for {finding['owner']}")

        # Offer integration only when it is the last outstanding requirement.
        if not todo["closure_blockers"]:
            actions.append(dict(command="close", expected_version=session_version))
        elif not self.problems(require_integration=False):
            actions.append(dict(command="integrate", expected_version=session_version))

    def coverage_tasks(self, todo, pending):
        """Append staffing, writer handoff, publication and reviewer pass options to root's todo."""
        actions = todo["actions"]
        reviewers = [assignment for assignment in todo["assignments"] if assignment["role"] == "reviewer"]
        writers = [assignment for assignment in todo["assignments"] if assignment["role"] == "writer"]
        build = todo["mode"] == "build"

        # Coverage gates both entry into WRITE and handoff to another writer.
        if not self.review_gaps():
            for writer in writers:
                if not writer["active"]:
                    actions.append(dict(command="switch", name=writer["actor"], expected_version=todo["version"]))

        # Sealing pauses the writer and permits publication. Another switch discards that candidate.
        if todo["phase"] == "WRITE":
            if self.session["candidate"]:
                actions.append(dict(command="advance", submission=self.session["candidate"], expected_version=todo["version"]))
            else:
                writer = next(writer for writer in writers if writer["active"])
                todo["waiting_for"].append(f"{writer['actor']} submission or confirmed handoff")
            return

        # In REVIEW, cover missing owners before offering changes to existing passes.
        if build and not writers:
            actions.append(dict(command="assign", role="writer", expected_version=todo["version"]))
        for owner in self.uncovered_owners():
            actions.append(dict(command="assign", role="reviewer", owner=owner, expected_version=todo["version"]))

        # Outstanding reports prevent both release and restart. A build also
        # needs a published submission before suggesting an integrated review.
        for reviewer in reviewers:
            if any(work_pass["actor"] == reviewer["actor"] for work_pass in pending):
                continue
            target = dict(name=reviewer["actor"], expected_version=reviewer["version"])
            needs_pass = reviewer["checkpoint"] != todo["checkpoint"] or (build and reviewer["phase"] == "initial")
            if not needs_pass and reviewer["active"]:
                actions.append(dict(command="release", **target))
            needs_verification = any(
                finding["owner"] == reviewer["owner"] and finding["status"] in AWAITING_VERIFICATION
                for finding in todo["findings"]
            )
            if (needs_pass or needs_verification) and (not build or self.session["submission"]):
                actions.append(dict(command="start", **target))

    def participant_tasks(self, todo, pending):
        """Append pass-specific actions and waits without granting project access."""
        if todo["role"] == "writer":
            self.writer_tasks(todo)
            return

        actions = todo["actions"]
        waits = todo["waiting_for"]
        if todo["phase"] == "WRITE":
            waits.append("root publication before review")
            return
        if not pending:
            waits.append("root instructions or release")
            return

        # Submission freezes critique until root rejects the report. Corrections
        # reuse all eligible events, so fresh critique is required only if none remain.
        for work_pass in pending:
            pass_id = work_pass["id"]
            if pass_id not in todo["awaiting_report"]:
                waits.append(f"root decision on report for pass {pass_id}")
                continue
            if self.has_rejection(pass_id):
                waits.append(f"contact root for correction instructions for pass {pass_id}")
            actions.append({"command": "find", "pass": pass_id})
            critiques = self.eligible_critique(work_pass)
            if critiques:
                actions.append({"command": "report", "pass": pass_id, "critique": critiques})

        # Only an unreported review-phase pass can change a finding's disposition.
        if self.is_initial_reviewer or todo["pass"] not in todo["awaiting_report"]:
            return
        for finding in todo["findings"]:
            status = finding["status"]
            target = {"id": finding["id"], "expected_version": finding["version"], "pass": todo["pass"]}
            if status in AWAITING_VERIFICATION:
                actions.append(dict(command="verify", **target))
            if status in AWAITING_VERIFICATION | RESOLVED:
                actions.append(dict(command="reopen", **target))

    def writer_tasks(self, todo):
        """Append submission and finding options for the writer's current pass."""
        actions = todo["actions"]
        waits = todo["waiting_for"]
        current = {"pass": todo["pass"]}
        if todo["project_access"] == "write":
            actions.append(dict(command="submit", **current))
        elif todo["phase"] == "WRITE":
            waits.append("root publication or switch")
            return
        else:
            waits.append("root switch before project access")

        # Paused writers can respond in REVIEW using existing evidence. A fix
        # additionally requires publication, even if a different writer submitted.
        for finding in todo["findings"]:
            if finding["status"] != "OPEN":
                continue
            target = dict(id=finding["id"], expected_version=finding["version"], **current)
            actions.append(dict(command="defend", **target))
            if self.session["submission"]:
                actions.append(dict(command="fix", **target))
            else:
                waits.append(f"root publication before fixing {finding['id']}")

    def unchanged_finds(self, report: dict) -> dict:
        """Map cited FIND events to current snapshots root can inspect from a complete cache."""
        # Corrections need full event review, including any citations retained from earlier reports.
        if self.has_rejection(report["pass"]):
            return {}

        matches = {}
        for event_id in report["critique"]:
            event = self.store.load_event(event_id)
            if not event or event["command"] != "find":
                continue
            if event["actor"] != report["actor"] or event["pass"] != report["pass"]:
                continue

            # Compare the entire original snapshot. Even an observation advances its version.
            finding = event["record"]
            if finding == self.records.get(finding["id"]):
                matches[event_id] = fields(finding, "id", "version")
        return matches

    def read(self, command, **args):
        """Serve root-only queries and personal history before filtering ordinary reads by assignment."""
        if command == "show" and args.get("citations"):
            require(self.actor == ROOT, "root required")
            report = self.get("report", args["id"])
            return dict(report, unchanged_finds=self.unchanged_finds(report))

        if command in {"preflight", "export"}:
            require(self.actor == ROOT, "root required")
            if command == "preflight":
                problems = self.problems()
                return dict(ready=not problems, problems=problems)
            return dict(records=list(self.records.values()), events=list(self.store.iter_events()))

        # Actors can recover their own event history even after release.
        if command == "history" and args["mine"]:
            # Sealing a candidate also updates root-only session state.
            return [
                event
                for event in self.store.iter_events()
                if event["actor"] == self.actor and (self.actor == ROOT or event["record"]["kind"] != "session")
            ]

        # Paused writers still need their findings. Released reviewers can only read their own history.
        require(self.actor == ROOT or self.assignment["active"] or self.assignment["role"] == "writer", "assignment ended")
        visible = self.visible_records()
        if command == "status":
            return self.status(visible)
        if command == "todo":
            if args["since"]:
                return self.finding_changes(visible, args["since"])
            return self.todo(visible, args["full"], args["current"])

        record = visible.get(args["id"])
        if command == "show":
            if self.actor == ROOT:
                record = record or self.store.load_event(args["id"])
            require(record, "record unavailable. Use a visible record ID for show or history --mine for your events")
            return record
        require(record)

        # Follow aliases only through visible records. Initial reviewers may have
        # authored an earlier version of a finding that root has since merged.
        require(record["kind"] == "finding")
        canonical = visible.get(record.get("canonical"), record)
        ids = {canonical["id"], *canonical.get("aliases", [])}
        return [
            event
            for event in self.store.iter_events()
            if event["record"]["id"] in ids and (not self.is_initial_reviewer or event["actor"] == self.actor)
        ]



    # ------------------------------
    # Mutation routing and session setup
    # ------------------------------

    def write(self, args: dict) -> dict:
        """Fence receipt-based cache updates with both revisions under the same write lock."""
        previous = self.revision(self.visible_records()) if self.session else None
        receipt = self.mutate(args)
        return dict(receipt, previous_revision=previous, revision=self.revision(self.visible_records()))

    def mutate(self, args: dict) -> dict:
        """Route one mutation. Root commands target the session unless dispatched to a specific record."""
        command = args["command"]
        if command == "init":
            return self.initialize(args)

        require(args["epoch"] == self.session["epoch"], "read todo and use the current recovery epoch")
        if self.session["status"] == "STOPPED" and self.actor == ROOT and command == "deliver":
            # Preserve the exact stop snapshot, including pending recovery. Only
            # the due notice changes. Its version fences duplicate confirmations.
            return self.decide(command, args)
        require(self.session["status"] == "ACTIVE", "session ended")
        if self.session["recovery"] == "PENDING":
            require(command in {"reconcile", "recover", "stop"}, "reconcile before resuming")
        if self.actor != ROOT:
            require(command not in {"root-find", "invalidate-check"}, "root required")
            return self.participant(command, args)

        if command == "reopen":
            require(args["pass"] is None, "root must omit --pass when reopening a finding")
        if self.session["phase"] == "WRITE":
            # A reported regression can require an immediate block on the original ID.
            # Other dispositions, including disputes, still wait for REVIEW.
            reopening_resolution = command == "reopen" and self.get("finding", args["id"])["status"] in RESOLVED
            require(reopening_resolution or command in {"switch", "advance", "recover", "stop", "root-find", "block", "deliver"}, "wait for REVIEW")
        if command == "assign":
            return self.assign(args)
        require(command != "find", "find requires a reviewer pass. Use root-find with the session version")
        if command == "root-find":
            result = self.root_find(args)
        elif command in {"start", "release"}:
            result = self.update_reviewer(command, args)
        elif command in {"validate", "reject", "deliver"}:
            result = self.decide(command, args)
        elif command in {"accept", "defer", "block", "reopen", "merge"}:
            result = self.update_finding(command, args)
        else:
            expect_version(self.session, args.get("expected_version"))
            return self.coordinate(command, args)

        # A root decision changes the evidence for final reconciliation. Fence
        # pending attestations even if a reopened issue is already resolved again.
        self.update_session(command, integration=None)
        return result

    def initialize(self, args):
        """Create the first checkpoint with all required checks outstanding."""
        require(self.session is None, "already initialized")
        require(not args["low_effort"] or args["mode"] == "build", "--low-effort requires --mode build")
        session = new_record(
            "session", **fields(args, "brief", "mode", "constraints", "low_effort"), has_published=False,
            checkpoint="C1", phase="REVIEW", candidate=None, submission=None,
            checks=dict.fromkeys(args["check"]), epoch=None, status="ACTIVE", integration=None, recovery=None,
        )
        return self.save(session, "init")



    # ------------------------------
    # Assignments and pass obligations
    # ------------------------------

    def issue_pass(self, assignment, command):
        """Save the pass first so the assignment snapshot can point to it."""
        inputs = fields(self.session, "checkpoint", "constraints")
        work_pass = new_record(
            "pass", **fields(assignment, "actor", "role", "phase", "owner"),
            assignment=assignment["id"], epoch=self.session["epoch"], **inputs,
        )
        self.save(work_pass, command)
        return self.save({**assignment, **inputs, "pass": work_pass["id"]}, command)

    def has_rejection(self, pass_id: str) -> bool:
        """A correction needs explicit read authorization after any rejection on this pass."""
        return any(report["pass"] == pass_id and report["status"] == "REJECTED" for report in self.of_kind("report"))

    def report_for(self, work_pass) -> Optional[dict]:
        """Rejected reports stay on file but allow a corrected submission."""
        for report in self.of_kind("report"):
            if report["pass"] == work_pass["id"] and report["status"] != "REJECTED":
                return report
        return None

    def report_required(self, work_pass) -> bool:
        """Only reviewer passes from this checkpoint contribute to coverage."""
        return work_pass["role"] == "reviewer" and work_pass["checkpoint"] == self.session["checkpoint"]

    def validated(self, work_pass) -> bool:
        """Check for root validation, including validation of a corrected report."""
        report = self.report_for(work_pass)
        return report is not None and report["status"] == "VALIDATED"

    @property
    def reviewers_deferred(self) -> bool:
        """Only first publication ends deferral. Switch and recovery can clear the current submission."""
        return self.session["low_effort"] and not self.session["has_published"]

    def assign(self, args):
        """Reserve a unique actor and issue the first pass. Writers start paused."""
        expect_version(self.session, args["expected_version"])
        assignments = self.of_kind("assignment")
        actor = args["name"]
        require(actor != ROOT and not any(existing["actor"] == actor for existing in assignments), "actor name in use")

        owner = self.assignment_owner(args, assignments)
        writer = args["role"] == "writer"
        if writer:
            phase = "write"
        else:
            require(not self.reviewers_deferred, "publish before assigning low-effort build reviewers")
            phase = "review" if self.session["low_effort"] else "initial"

        # Staffing changes consume the session version before recording the new pass.
        self.update_session("assign", integration=None)
        assignment = new_record(
            "assignment", actor=actor, active=not writer, owner=owner, phase=phase,
            **fields(args, "parent", "role", "scope"),
        )
        return self.issue_pass(assignment, "assign")

    def assignment_owner(self, args, assignments) -> str:
        """Validate delegation and determine whose findings the assignment may access."""
        writer = args["role"] == "writer"
        parent = None
        if args["parent"] != ROOT:
            parent = self.assignment_for(args["parent"])
            require(parent["role"] == args["role"] and (writer or parent["active"]), "invalid parent")
            if not writer:
                # Low effort reviewers enter review before their first report. Once assessed,
                # parents can request nested reviews on later passes without reporting again first.
                assessed = any(
                    report["assignment"] == parent["id"] and report["status"] == "VALIDATED"
                    for report in self.of_kind("report")
                )
                require(parent["phase"] == "review" and assessed, "validate and acknowledge the parent assessment first")

        writers = [assignment["actor"] for assignment in assignments if assignment["role"] == "writer"]
        if writer:
            require(self.session["mode"] == "build" and not args["owner"], "invalid writer assignment")
            return args["name"]

        # Nested reviewers inherit the parent's owner. Root owns all review-only findings.
        owners = [ROOT] if self.session["mode"] == "review" else writers
        if parent:
            owners = [parent["owner"]]

        owner = args["owner"]
        if not owner and len(owners) == 1:
            owner = owners[0]
        require(owner in owners, "select an assigned owner")
        return owner

    def switch_writer(self, name):
        """Enter WRITE and discard any sealed candidate. Only low effort builds defer coverage until first publication."""
        target = self.assignment_for(name)
        require(target["role"] == "writer" and not target["active"], "select a paused writer")
        gaps = self.review_gaps()
        require(not gaps, ", ".join(gaps))

        # Pause the outgoing writer before clearing publication and issuing the new pass.
        for assignment in self.of_kind("assignment"):
            if assignment["role"] == "writer" and assignment["active"]:
                self.save(revised(assignment, active=False), "switch")
        self.update_session(
            "switch", phase="WRITE", candidate=None, submission=None,
            checks=dict.fromkeys(self.session["checks"]), integration=None,
        )
        return self.issue_pass(revised(target, active=True), "switch")

    def update_reviewer(self, command, args):
        """Start or release only after validation of this reviewer's current reports."""
        actor = args["name"]
        assignment = self.assignment_for(actor)
        expect_version(assignment, args["expected_version"])
        require(assignment["role"] == "reviewer", "reviewer required")
        for work_pass in self.of_kind("pass"):
            if work_pass["actor"] == actor and self.report_required(work_pass):
                require(self.validated(work_pass), "outstanding reports")

        if command == "release":
            require(assignment["active"], "already released")
            return self.save(revised(assignment, active=False), command)
        return self.issue_pass(revised(assignment, active=True, phase="review"), command)



    # ------------------------------
    # Participant work and root decisions
    # ------------------------------

    def participant(self, command, args):
        """Check pass ownership and scope before dispatching a non-root mutation."""
        assignment = self.assignment
        require(args.get("pass") == assignment["pass"], "use the current pass")
        work_pass = self.get("pass", assignment["pass"])
        if assignment["role"] == "writer":
            if self.session["phase"] == "WRITE":
                require(assignment["active"], "wait for root switch or publication")
            if command == "submit":
                return self.seal_candidate(work_pass, args)
            require(command in {"fix", "defend"})
            return self.update_finding(command, args, work_pass)

        require(assignment["active"], "assignment ended")
        require(self.session["phase"] == "REVIEW", "wait for REVIEW")
        return self.reviewer_command(command, args, work_pass)

    def seal_candidate(self, work_pass, args):
        """Seal the active writer's submission for root and return its receipt before publication."""
        require(self.project_access() == "write", "active writer required")
        details = fields(args, "changes", "checks", "uncertainties")

        # Record the candidate, then pause its author before pointing the session
        # at it. All three events commit together. Only advance shares the draft.
        candidate = self.save(new_record("submission", **self.pin(work_pass), **details), "submit")
        self.save(revised(self.assignment, active=False), "submit")
        self.update_session("submit", candidate=candidate["id"])
        return candidate

    def reviewer_command(self, command, args, work_pass):
        """A pass accepts critique until reported. Only a current review can change disposition."""
        require(not self.report_for(work_pass), "pass already reported")
        if command == "report":
            return self.report(work_pass, args)
        if command == "find":
            finding = new_record("finding", **self.pin(work_pass), status="OPEN", owner=work_pass["owner"], **self.critique(args))
            return self.save(finding, command, **{"pass": work_pass["id"]})

        if self.is_initial_reviewer and command == "observe":
            raise ValueError("initial reviewers must use find for fresh critique. Root can merge duplicates")
        require(not self.is_initial_reviewer and command in {"observe", "verify", "reopen"})
        return self.update_finding(command, args, work_pass)

    @staticmethod
    def pin(work_pass) -> dict:
        """Copy actor, assignment and checkpoint. The pass ID links to the original constraints."""
        return {**fields(work_pass, "actor", "assignment", "checkpoint"), "pass": work_pass["id"]}

    @staticmethod
    def critique(args):
        """Select the evidence and proposed action shared by findings and observations."""
        return fields(args, "severity", "location", "evidence", "impact", "action", "check")

    def root_find(self, args):
        """Root findings belong to the current checkpoint and never supply reviewer coverage."""
        expect_version(self.session, args["expected_version"])
        owner = args["owner"]
        if self.session["mode"] == "review":
            require(owner in {None, ROOT}, "root owns review-only findings")
            owner = ROOT
        else:
            writers = [a["actor"] for a in self.of_kind("assignment") if a["role"] == "writer"]
            require(owner in writers, "select an assigned writer with --owner")
            if self.session["phase"] == "WRITE":
                require(self.assignment_for(owner)["active"], "select the active writer before submission")
        finding = new_record("finding", actor=ROOT, checkpoint=self.session["checkpoint"], status="OPEN", owner=owner, **self.critique(args))
        return self.save(finding, "root-find")

    def eligible_critique(self, work_pass):
        """Keep valid events in creation order across all corrections of one pass."""
        # Exclusions accumulate. A prose-only rejection stores an empty list.
        # A missing list could hide invalid citations, so stop before reusing them.
        excluded = set()
        for report in self.of_kind("report"):
            if report["pass"] != work_pass["id"] or report["status"] != "REJECTED":
                continue
            require("invalid_critique" in report, "missing Report.invalid_critique, check the session database")
            excluded.update(report["invalid_critique"])

        # Filter by command before reading pass. Other events may lack a pass ID.
        return [
            event["event_id"]
            for event in self.store.iter_events()
            if event["actor"] == work_pass["actor"]
            and event["command"] in {"find", "observe"}
            and event["pass"] == work_pass["id"]
            and event["event_id"] not in excluded
        ]

    def check_critique(self, work_pass, cited):
        """Require a nonempty, complete set of event IDs with no repeats, in any order."""
        eligible = self.eligible_critique(work_pass)
        require(eligible, "record fresh critique for this pass before reporting")
        require(len(cited) == len(eligible) and set(cited) == set(eligible),
                "cite every eligible find or observe event_id from the todo report action exactly once")

    def report(self, work_pass, args):
        """Save each submission or correction as a separate report for root's decision."""
        self.check_critique(work_pass, args["critique"])
        report = new_record("report", **self.pin(work_pass), status="SUBMITTED", **fields(args, "text", "critique"))
        return self.save(report, "report")

    def decide(self, command, args):
        """Record root's delivery confirmation or decision on a specific report version."""
        if command == "deliver":
            notice = self.get("notice", args["id"])
            expect_version(notice, args["expected_version"])
            require(notice["status"] == "DUE", "notice already delivered")
            return self.save(revised(notice, status="DELIVERED", evidence=args["evidence"]), command)

        report = self.records.get(args["id"])
        require(report and report["kind"] == "report", f"use REPORT_ID and report version from the {command} action in todo")
        expect_version(report, args["expected_version"])
        work_pass = self.get("pass", report["pass"])
        require(self.report_required(work_pass), "report superseded")
        require(report["status"] == "SUBMITTED", "report already decided")

        # Exclude only cited events. The underlying findings keep their own dispositions.
        if command == "reject":
            invalid = args["invalid_critique"]
            require(len(invalid) == len(set(invalid)) and set(invalid).issubset(report["critique"]),
                    "use distinct --invalid-critique event_id values cited by this report")
            return self.save(revised(report, status="REJECTED", reason=args["reason"], invalid_critique=invalid), command)

        return self.save(revised(report, status="VALIDATED"), command)



    # ------------------------------
    # Finding transitions and merges
    # ------------------------------

    def update_finding(self, command, args, work_pass=None):
        """Apply one versioned change. Root acts on the session's current checkpoint."""
        finding = self.get("finding", args["id"])
        require(not work_pass or finding["owner"] == work_pass["owner"])
        expect_version(finding, args["expected_version"])
        require(finding["status"] != "MERGED", "use the canonical finding")

        if command == "merge":
            return self.merge(finding, args)
        if command == "observe":
            # Keep the original finding intact, including when a late pass observes it.
            observation = {**self.pin_event(work_pass), **self.critique(args)}
            receipt = self.save(revised(finding), command, **observation)
            return dict(receipt, observation=dict(observation, actor=self.actor, event_id=receipt["event_id"]))

        status = self.next_status(finding["status"], command, args)
        if command == "block":
            # A notice remains due even if the finding is resolved before delivery.
            notice = new_record("notice", status="DUE", finding=finding["id"], impact=finding["impact"], **fields(args, "missing", "resume"))
            self.save(notice, command)

        decision = {key: args[key] for key in ("evidence", "reason", "missing", "resume") if key in args}
        decision.update(actor=self.actor, command=command, **self.pin_event(work_pass))
        return self.save(revised(finding, status=status, decision=decision), command)

    def next_status(self, status: str, command: str, args: dict) -> str:
        """Validate a finding transition before recording any side effects."""
        if command == "fix":
            require(self.session["submission"], "publish a writer submission before fixing")
            require(status == "OPEN", "reopen before fixing")
            return "PENDING_VERIFICATION"
        if command == "defend":
            require(status == "OPEN", "reopen before disputing")
            return "DISPUTED"
        if command == "verify":
            require(status in AWAITING_VERIFICATION, "nothing to verify")
            return "VERIFIED"
        if command == "reopen":
            require(status != "OPEN", "already open")
            require(self.actor == ROOT or status in AWAITING_VERIFICATION | RESOLVED,
                    "only root can reopen a disputed, blocked or deferred finding")
            return "OPEN"
        if command == "accept":
            expect_version(self.session, args["session_version"])
            require(status in ACCEPTABLE, "accept requires OPEN, DISPUTED or PENDING_RECHECK")
            return "ACCEPTED"
        if command == "defer":
            require(status not in RESOLVED, "reopen before deferring")
            return "DEFERRED"
        if command == "block":
            require(status in BLOCKABLE, "reopen before blocking")
            return "BLOCKED"
        raise ValueError("invalid finding operation")

    def pin_event(self, work_pass: Optional[dict]) -> dict:
        """Use the participant's pass for findings and the current session for root decisions."""
        if work_pass:
            return fields(self.pin(work_pass), "pass", "assignment", "checkpoint")
        return fields(self.session, "checkpoint")

    def merge(self, canonical, args):
        """Redirect the duplicate and all its aliases directly to the surviving finding."""
        duplicate = self.get("finding", args["duplicate"])
        expect_version(duplicate, args["other_version"])
        can_merge = (
            duplicate["id"] != canonical["id"]
            and duplicate["status"] != "MERGED"
            and duplicate["owner"] == canonical["owner"]
        )
        require(can_merge, "select distinct canonical findings with one owner")

        redirected = [duplicate["id"], *duplicate.get("aliases", [])]
        for alias_id in redirected:
            alias = self.get("finding", alias_id)
            self.save(revised(alias, status="MERGED", canonical=canonical["id"], aliases=[]), "merge")

        # A merge may combine conflicting decisions. Require a fresh disposition.
        aliases = [*canonical.get("aliases", []), *redirected]
        decision = dict(command="merge", actor=ROOT, reason=args["reason"], **self.pin_event(None))
        updated = revised(canonical, aliases=aliases, status="OPEN", severity=args["severity"], decision=decision)
        return self.save(updated, "merge")



    # ------------------------------
    # Publication, recovery and closure
    # ------------------------------

    def coordinate(self, command, args):
        """Apply a root command after the session version check."""
        if command == "switch":
            return self.switch_writer(args["name"])
        if command in {"advance", "recover"}:
            return self.invalidate(command, args)
        if command in {"check", "invalidate-check"}:
            return self.update_check(command, args)
        if command == "integrate":
            problems = self.problems(require_integration=False)
            require(not problems, ", ".join(problems))
            return self.update_session(command, integration=args["evidence"])
        if command == "reconcile":
            require(self.session["recovery"] == "PENDING", "no recovery in progress")
            return self.update_session(command, recovery="RECONCILED", provenance=args["evidence"], integration=None)
        if command == "stop":
            return self.stop(args["reason"], compact=args.get("compact", False))

        require(command == "close", "root operation required")
        problems = self.problems()
        require(not problems, ", ".join(problems))
        return self.update_session(command, status="CLOSED")

    def stop(self, reason, *, compact):
        """Save all outstanding work and pre-stop blockers, optionally shortening the receipt."""
        outstanding = [finding for finding in self.of_kind("finding") if finding["status"] not in RESOLVED | {"MERGED"}]
        receipt = self.update_session("stop", status="STOPPED", reason=reason, outstanding=outstanding, problems=self.problems())
        if not compact:
            return receipt

        # Build a separate reply to keep the full session and event snapshots intact.
        summary = fields(receipt, "id", "version", "event_id", "status", "checkpoint", "epoch", "problems")
        summary["outstanding"] = [fields(finding, "id", "version", "owner", "status") for finding in outstanding]
        return summary

    def update_check(self, command, args):
        """Record or withdraw one check and require fresh integration at this checkpoint."""
        name = args["name"]
        checks = self.session["checks"].copy()
        require(name in checks, "unknown check")

        # Keep the withdrawal reason on the event. Only passing evidence belongs in the live checks.
        if command == "invalidate-check":
            require(checks[name], "no passing evidence to invalidate")
            checks[name] = None
            details = fields(args, "name", "reason")
            receipt = self.save(revised(self.session, checks=checks, integration=None), command, **details)
        else:
            checks[name] = args["evidence"]
            details = fields(args, "name", "evidence")
            receipt = self.update_session(command, checks=checks, integration=None)

        # The event holds the complete snapshot. Keep the receipt limited to this check.
        return {
            **fields(receipt, "kind", "id", "version", "mode", "submission", "integration", "event_id"),
            **self.routing(),
            **details,
        }

    def invalidate(self, command, args):
        """Enter a new REVIEW checkpoint, clear checks and integration, and refresh passes."""
        # Replacing constraints must name every check again, including any that still apply.
        require((args["constraints"] is None) == (args["check"] is None),
                "supply --constraints and the complete --check list together")

        recovering = command == "recover"
        # A restored backup can reuse old versions. A fresh epoch rejects queued
        # writes, and reconciliation must precede normal work on the new passes.
        if recovering:
            changes = dict(epoch=new_id(), recovery="PENDING", provenance=None, reason=args["reason"], submission=None)
        elif self.session["mode"] == "build":
            require(self.session["candidate"] and args["submission"] == self.session["candidate"],
                    "publish the current sealed candidate")
            changes = dict(submission=args["submission"], has_published=True)
        else:
            require(not args["submission"], "review mode has no writer submissions")
            gaps = self.review_gaps()
            require(not gaps, ", ".join(gaps))
            changes = {}

        # Save the new checkpoint first so decisions and passes inherit its inputs.
        checkpoint = "C" + str(int(self.session["checkpoint"][1:]) + 1)
        result = self.update_session(
            command, **changes, phase="REVIEW", checkpoint=checkpoint, candidate=None,
            constraints=args["constraints"] or self.session["constraints"],
            checks=dict.fromkeys(args["check"] or self.session["checks"]), integration=None,
        )
        # Require fresh evidence for prior resolutions and outstanding verification.
        for finding in self.of_kind("finding"):
            if finding["status"] in RESOLVED | AWAITING_VERIFICATION:
                # Keep the last FIX, VERIFY or ACCEPT as the basis for rechecking.
                # The event records this reset separately, even across repeated resets.
                self.save(revised(finding, status="PENDING_RECHECK"), command, checkpoint=checkpoint)
            elif finding["status"] != "MERGED":
                # Invalidate queued decisions even when the disposition stays the same.
                self.save(revised(finding), command)

        # Writers always pause. Advance moves only active reviewers into review.
        # Recovery restarts every reviewer in their previous phase, so initial
        # reviewers remain isolated and released reviewers get fresh passes too.
        for assignment in self.of_kind("assignment"):
            if assignment["role"] == "writer":
                updated = revised(assignment, active=False)
            elif recovering or assignment["active"]:
                phase = assignment["phase"] if recovering else "review"
                updated = revised(assignment, active=True, phase=phase)
            else:
                # Reject queued START requests but keep the released reviewer's old pass and inputs.
                self.save(revised(assignment), command)
                continue
            self.issue_pass(updated, command)
        return result

    def problems(self, require_integration=True) -> list:
        """Compute the same gates for preflight and the final close transaction."""
        session = self.session
        problems = []
        if session["status"] != "ACTIVE":
            problems.append("session ended")
        if session["recovery"] == "PENDING":
            problems.append("reconcile restored state")
        if session["phase"] != "REVIEW":
            problems.append("finish writing and publish for REVIEW")
        if require_integration and not session["integration"]:
            problems.append("review integrated result and reconcile findings")

        for name, evidence in session["checks"].items():
            if not evidence:
                problems.append(f"run check {name}")
        for notice in self.of_kind("notice"):
            if notice["status"] == "DUE":
                problems.append(f"deliver notice {notice['id']}")
        for finding in self.of_kind("finding"):
            if finding["status"] not in RESOLVED | {"MERGED"}:
                problems.append(f"{finding['status']} {finding['id']}")
        problems.extend(self.review_gaps())
        if session["mode"] == "build" and not session["submission"]:
            problems.append("publish a writer submission")
        for reviewer in self.of_kind("assignment"):
            if reviewer["role"] != "reviewer":
                continue
            if reviewer["active"]:
                problems.append(f"active reviewer {reviewer['actor']}")
            if session["submission"] and reviewer["phase"] == "initial":
                problems.append(f"missing integrated review for {reviewer['actor']}")
        return problems

    def uncovered_owners(self):
        """List owners who need a reviewer assignment for both switch checks and staffing hints."""
        # Only low effort builds defer reviewers until first publication. Publication still gates closure.
        if self.reviewers_deferred:
            return []

        assignments = self.of_kind("assignment")
        covered = {assignment["owner"] for assignment in assignments if assignment["role"] == "reviewer"}
        owners = [ROOT]
        if self.session["mode"] == "build":
            owners = [assignment["actor"] for assignment in assignments if assignment["role"] == "writer"]
        return [owner for owner in owners if owner not in covered]

    def review_gaps(self):
        """Check each owner, including released reviewers whose coverage expired."""
        gaps = [f"assign reviewer for {owner}" for owner in self.uncovered_owners()]
        if self.session["mode"] == "build" and not any(a["role"] == "writer" for a in self.of_kind("assignment")):
            gaps.append("assign writer")
        for reviewer in self.of_kind("assignment"):
            if reviewer["role"] == "reviewer" and reviewer["checkpoint"] != self.session["checkpoint"]:
                gaps.append(f"missing current review for {reviewer['actor']}")
        for work_pass in self.of_kind("pass"):
            if self.report_required(work_pass) and not self.validated(work_pass):
                gaps.append(f"missing validated report for pass {work_pass['id']}")
        return gaps
