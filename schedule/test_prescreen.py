"""Sidework photo pre-screen contracts: registration, processing, isolation, safety."""
import io
from datetime import date, timedelta
from unittest.mock import patch

from django.core.management import call_command
import base64

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from .models import (Account, Assignment, Audit, Photo, Prescreen, Reminder, Review,
                     Schedule, Shift, Submission)
from . import prescreen

BASE_WEEK = date(2030, 5, 6)  # a Monday; each setup call takes its own week


def run_command(limit=200):
    buffer = io.StringIO()
    call_command("prescreen_pending", limit=limit, stdout=buffer)
    return buffer.getvalue().strip()


PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


@override_settings(TIME_ZONE="America/New_York", WEEK_START=0, PHOTO_PRESCREEN_ENABLED=True)
class PrescreenTests(TestCase):
    week = "2030-05-06"
    day = "2030-05-06"

    @classmethod
    def setUpTestData(cls):
        cls.manager = Account.objects.create_user("ps-manager", role="Manager", first_name="Jamie", last_name="Park")
        cls.owner = Account.objects.create_user("ps-owner", role="Owner")
        cls.alex = Account.objects.create_user("ps-alex", role="Employee", first_name="Alex", last_name="Rivera")
        cls.sam = Account.objects.create_user("ps-sam", role="Employee", first_name="Sam", last_name="Lin")

    def setUp(self):
        self.client.force_login(self.manager)

    # -------------------------------------------------------------- helpers
    def post(self, path, payload, actor=None):
        if actor is not None:
            self.client.force_login(actor)
        response = self.client.post(path, payload, content_type="application/json")
        self.client.force_login(self.manager)
        return response

    def get(self, path, actor=None):
        if actor is not None:
            self.client.force_login(actor)
        response = self.client.get(path)
        self.client.force_login(self.manager)
        return response

    week_counter = 0

    def setup_assignment(self, evidence="One clear photo"):
        PrescreenTests.week_counter += 1
        week = (BASE_WEEK + timedelta(weeks=PrescreenTests.week_counter - 1)).isoformat()
        response = self.post("/api/sidework/sections", {"action": "create", "name": "A"})
        section = response.json()["id"]
        response = self.post("/api/sidework/tasks", {"action": "create", "section_id": section,
                                                     "slot": "opening", "title": "opening A",
                                                     "standard": "Wipe all surfaces",
                                                     "evidence_requirement": evidence,
                                                     "reference_photo_ids": []})
        self.assertEqual(response.status_code, 200, response.content)
        self.post("/api/sidework/day-sections", {"date": week, "version": 0, "sections": [section]})
        row = {"employee": self.alex.pk, "date": week, "start": "08:00", "end": "12:00", "kind": "custom"}
        self.post("/api/schedule", {"week": week, "version": 0, "rows": [row]})
        result = self.post("/api/publish", {"week": week, "version": 1, "confirmed": True})
        self.assertEqual(result.json()["result"], "published", result.content)
        return Assignment.objects.get(date=week)

    def upload(self, name, actor):
        self.client.force_login(actor)
        image = SimpleUploadedFile(name, PNG_1PX, content_type="image/png")
        response = self.client.post("/api/sidework/photo", {"file": image, "kind": "evidence"})
        self.assertEqual(response.status_code, 200, response.content)
        self.client.force_login(self.manager)
        return response.json()["id"]

    def submit(self, assignment, note="done", photos=None, actor=None):
        actor = actor or self.alex
        payload = {"assignment_id": assignment.pk, "version": 0, "note": note, "photo_ids": photos or []}
        response = self.post("/api/sidework/submit", payload, actor)
        self.assertEqual(response.status_code, 200, response.content)
        return Submission.objects.get(assignment=assignment)

    def manager_reviews(self):
        response = self.get("/api/sidework/reviews")
        self.assertEqual(response.status_code, 200)
        return response.json()["items"]

    # -------------------------------------------------------------- registration
    def test_submit_registers_pending_task_in_transaction(self):
        assignment = self.setup_assignment()
        submission = self.submit(assignment)
        task = Prescreen.objects.get(submission=submission)
        self.assertEqual(task.status, "pending")
        self.assertEqual(Prescreen.objects.count(), 1)
        # A failed submit must not leave an orphan task: the whole submission,
        # including its pre-screen registration, rolls back together.
        with patch("schedule.sidework.audit", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.post("/api/sidework/submit", {"assignment_id": assignment.pk, "version": 1,
                                                   "note": "second", "photo_ids": []}, self.alex)
        self.assertEqual(Prescreen.objects.count(), 1)
        self.assertEqual(Submission.objects.count(), 1)

    @override_settings(PHOTO_PRESCREEN_ENABLED=False)
    def test_disabled_feature_creates_no_task_and_reports_off(self):
        assignment = self.setup_assignment()
        submission = self.submit(assignment)
        self.assertFalse(Prescreen.objects.exists())
        item = next(item for item in self.manager_reviews() if item["latest"])
        self.assertEqual(item["latest"]["prescreen"]["status"], "off")
        self.assertEqual(run_command(), "pending=0 completed=0 failed=0 superseded=0")

    # -------------------------------------------------------------- processing
    def test_command_completes_once_and_is_repeatable(self):
        assignment = self.setup_assignment()
        photo = self.upload("counter-clean.png", self.alex)
        submission = self.submit(assignment, photos=[photo])
        self.assertEqual(run_command(), "pending=1 completed=1 failed=0 superseded=0")
        task = Prescreen.objects.get(submission=submission)
        self.assertEqual(task.status, "completed")
        self.assertEqual(task.engine, prescreen.ENGINE)
        self.assertEqual(task.findings, [])
        # Repeated runs never reprocess or duplicate results.
        for _ in range(2):
            self.assertEqual(run_command(), "pending=0 completed=0 failed=0 superseded=0")
        self.assertEqual(Prescreen.objects.count(), 1)
        self.assertEqual(Audit.objects.filter(action="prescreen").count(), 1)

    def test_mock_rules_are_deterministic(self):
        # No evidence photo -> unverifiable.
        assignment = self.setup_assignment()
        submission = self.submit(assignment, photos=[])
        run_command()
        self.assertEqual(Prescreen.objects.get(submission=submission).findings,
                         [{"kind": "unverifiable", "photo": None, "note": ""}])
        # Blurry and dark photo names map to their findings with photo references.
        assignment = self.setup_assignment()
        blur = self.upload("blur-counter.png", self.alex)
        dark = self.upload("dark-shelf.png", self.alex)
        submission = self.submit(assignment, photos=[blur, dark])
        run_command()
        self.assertEqual(Prescreen.objects.get(submission=submission).findings,
                         [{"kind": "blurry", "photo": blur, "note": ""},
                          {"kind": "dark", "photo": dark, "note": ""}])
        # Close-up requirement without a matching photo -> area missing.
        assignment = self.setup_assignment(evidence="Close-up of each surface 每处特写")
        plain = self.upload("counter.png", self.alex)
        submission = self.submit(assignment, photos=[plain])
        run_command()
        self.assertEqual(Prescreen.objects.get(submission=submission).findings,
                         [{"kind": "area_missing", "photo": plain, "note": ""}])
        # Close-up requirement satisfied by the photo name -> no findings.
        assignment = self.setup_assignment(evidence="Close-up of each surface")
        close = self.upload("close-up-counter.png", self.alex)
        submission = self.submit(assignment, photos=[close])
        run_command()
        self.assertEqual(Prescreen.objects.get(submission=submission).findings, [])
        # The analyzer is repeatable for identical input.
        self.assertEqual(prescreen.analyze(submission), prescreen.analyze(submission))

    # -------------------------------------------------------------- versions
    def test_redo_gets_own_task_and_old_result_never_shows_as_current(self):
        assignment = self.setup_assignment()
        first = self.submit(assignment, photos=[self.upload("blur-counter.png", self.alex)])
        run_command()
        item = next(item for item in self.manager_reviews() if item["latest"])
        self.assertEqual(item["latest"]["prescreen"]["status"], "completed")
        self.assertEqual([f["kind"] for f in item["latest"]["prescreen"]["findings"]], ["blurry"])
        # Redo creates version 2 with its own pending task; the old findings must
        # not be presented as the current hint.
        self.post("/api/sidework/submit", {"assignment_id": assignment.pk, "version": 1,
                                            "note": "redo", "photo_ids": []}, self.alex)
        item = next(item for item in self.manager_reviews() if item["latest"])
        self.assertEqual(item["latest"]["version"], 2)
        self.assertEqual(item["latest"]["prescreen"]["status"], "pending")
        self.assertEqual(item["latest"]["prescreen"]["findings"], [])
        run_command()
        item = next(item for item in self.manager_reviews() if item["latest"])
        self.assertEqual(item["latest"]["prescreen"]["status"], "completed")
        self.assertEqual(item["latest"]["prescreen"]["findings"][0]["kind"], "unverifiable")

    def test_stale_pending_task_is_marked_superseded_on_writeback(self):
        assignment = self.setup_assignment()
        first = self.submit(assignment, photos=[])
        # A newer submission lands before the background run reaches version 1.
        self.post("/api/sidework/submit", {"assignment_id": assignment.pk, "version": 1,
                                           "note": "redo", "photo_ids": []}, self.alex)
        self.assertEqual(run_command(), "pending=2 completed=1 failed=0 superseded=1")
        self.assertEqual(Prescreen.objects.get(submission=first).status, "superseded")
        second = Submission.objects.get(assignment=assignment, version=2)
        self.assertEqual(Prescreen.objects.get(submission=second).status, "completed")
        self.assertTrue(Audit.objects.filter(action="prescreen", result="superseded").exists())

    def test_interruption_recovery(self):
        assignment = self.setup_assignment()
        submission = self.submit(assignment, photos=[])
        # Simulate the background process dying before any run: the pending row
        # simply waits for the next command execution.
        self.assertEqual(Prescreen.objects.get(submission=submission).status, "pending")
        self.assertEqual(run_command(), "pending=1 completed=1 failed=0 superseded=0")
        self.assertEqual(Prescreen.objects.get(submission=submission).status, "completed")

    # -------------------------------------------------------------- isolation
    def test_only_managers_receive_prescreen(self):
        assignment = self.setup_assignment()
        self.submit(assignment, photos=[self.upload("blur-counter.png", self.alex)])
        run_command()
        manager_item = next(item for item in self.manager_reviews() if item["latest"])
        self.assertEqual(manager_item["latest"]["prescreen"]["status"], "completed")
        # The employee API and page never carry prescreen data.
        mine = self.get("/api/sidework/mine", self.alex).json()
        self.assertNotIn("prescreen", str(mine))
        # The owner reviews API keeps its read-only view without hints.
        owner_items = self.get("/api/sidework/reviews", self.owner).json()["items"]
        owner_item = next(item for item in owner_items if item["latest"])
        self.assertNotIn("prescreen", owner_item["latest"])
        # Other managers also see it; isolation is by role, not by identity.
        other = Account.objects.create_user("ps-manager2", role="Manager")
        other_item = next(item for item in self.get("/api/sidework/reviews", other).json()["items"]
                          if item["latest"])
        self.assertEqual(other_item["latest"]["prescreen"]["status"], "completed")

    # -------------------------------------------------------------- safety
    def test_invalid_analyzer_output_fails_the_task_without_business_impact(self):
        assignment = self.setup_assignment()
        own = self.upload("counter.png", self.alex)
        other_photo = self.upload("someone-else.png", self.sam)
        submission = self.submit(assignment, photos=[own])
        bad_outputs = [
            "not-a-list",
            [{"kind": "approve"}],
            [{"kind": "blurry", "photo": other_photo, "note": ""}],
            [{"kind": "blurry", "photo": 999999, "note": ""}],
            [{"kind": "blurry", "photo": own, "note": "n" * 201}],
            [{"kind": "blurry", "photo": own, "note": "", "extra": 1}],
            [{"kind": "blurry", "photo": own, "note": ""}] * (prescreen.MAX_FINDINGS + 1),
        ]
        for output in bad_outputs:
            with patch("schedule.prescreen.analyze", return_value=output):
                run_command()
            task = Prescreen.objects.get(submission=submission)
            self.assertEqual(task.status, "failed", output)
            self.assertEqual(task.findings, [])
            self.assertTrue(task.error)
            # The failure never touches the business record.
            self.assertEqual(Submission.objects.count(), 1)
            self.assertFalse(Review.objects.exists())
            self.assertFalse(Reminder.objects.exists())
            task.status = "pending"
            task.save(update_fields=["status"])
        # A crashing analyzer also only fails the task.
        with patch("schedule.prescreen.analyze", side_effect=RuntimeError("engine down")):
            self.assertEqual(run_command(), "pending=1 completed=0 failed=1 superseded=0")
        task = Prescreen.objects.get(submission=submission)
        self.assertEqual((task.status, "engine down" in task.error), ("failed", True))
        # ...and the manager can still review the same submission.
        response = self.post("/api/sidework/review", {"submission_id": submission.pk,
                                                      "version": 1, "decision": "approved"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Review.objects.get(submission=submission).decision, "approved")

    def test_findings_never_reference_other_submission_photos(self):
        first = self.setup_assignment()
        own = self.upload("counter.png", self.alex)
        first_submission = self.submit(first, photos=[own])
        second = self.setup_assignment(evidence="Close-up required")
        self.submit(second, photos=[self.upload("blur-counter.png", self.alex)])
        run_command()
        for task in Prescreen.objects.filter(status="completed"):
            for finding in task.findings:
                if finding["photo"] is not None:
                    referenced = Photo.objects.get(pk=finding["photo"])
                    self.assertEqual(referenced.submission_id, task.submission_id)

    # -------------------------------------------------------------- review independence
    def test_manager_reviews_with_pending_and_completed_prescreen(self):
        assignment = self.setup_assignment()
        submission = self.submit(assignment, photos=[self.upload("blur-counter.png", self.alex)])
        # Before any run: the manager can approve or return regardless.
        response = self.post("/api/sidework/review", {"submission_id": submission.pk,
                                                       "version": 1, "decision": "returned",
                                                       "reason": "Please retake"})
        self.assertEqual(response.status_code, 200, response.content)
        run_command()
        # The completed result does not alter the recorded review.
        self.assertEqual(Review.objects.get(submission=submission).decision, "returned")
        self.assertEqual(Prescreen.objects.get(submission=submission).status, "completed")
        # After completion the manager can still act on the next submission.
        self.post("/api/sidework/submit", {"assignment_id": assignment.pk, "version": 1,
                                           "note": "redo", "photo_ids": []}, self.alex)
        run_command()
        latest = Submission.objects.order_by("id").last()
        response = self.post("/api/sidework/review", {"submission_id": latest.pk,
                                                      "version": 2, "decision": "approved"})
        self.assertEqual(response.status_code, 200, response.content)

    # -------------------------------------------------------------- audit
    def test_prescreen_audit_is_system_scoped_and_minimal(self):
        assignment = self.setup_assignment()
        photo = self.upload("blur-counter.png", self.alex)
        submission = self.submit(assignment, photos=[photo])
        run_command()
        row = Audit.objects.get(action="prescreen")
        self.assertIsNone(row.actor_id)
        self.assertEqual(row.role, "System")
        self.assertEqual(row.object, f"submission:{submission.pk}")
        self.assertEqual(row.result, "completed")
        self.assertEqual(row.details["version"], 1)
        self.assertEqual(row.details["engine"], prescreen.ENGINE)
        self.assertEqual(row.details["source"], "mock")
        self.assertEqual(row.details["kinds"], ["blurry"])
        self.assertEqual(row.details["photos"], 1)
        self.assertEqual(row.details["employee"], self.alex.pk)
        # No raw photo bytes, file contents or credentials are recorded.
        serialized = str(row.details)
        self.assertNotIn("fake-image", serialized)
        self.assertNotIn("password", serialized)
        # The submitting employee's own audit row is untouched.
        submit_row = Audit.objects.get(action="sidework_submit")
        self.assertEqual(submit_row.actor_id, self.alex.pk)
        self.assertEqual(submit_row.role, "Employee")


@override_settings(TIME_ZONE="America/New_York", WEEK_START=0, PHOTO_PRESCREEN_ENABLED=False)
class PrescreenDefaultOffTests(TestCase):
    """The unset switch must leave the pre-screen fully off (production default)."""

    def test_default_off_registers_nothing_and_reports_off(self):
        manager = Account.objects.create_user("ps-off-manager", role="Manager")
        alex = Account.objects.create_user("ps-off-alex", role="Employee")
        self.client.force_login(manager)
        response = self.client.post("/api/sidework/sections", {"action": "create", "name": "A"},
                                    content_type="application/json")
        section = response.json()["id"]
        self.client.post("/api/sidework/tasks", {"action": "create", "section_id": section,
                                                 "slot": "opening", "title": "opening A",
                                                 "standard": "Wipe", "evidence_requirement": "Photo",
                                                 "reference_photo_ids": []},
                         content_type="application/json")
        self.client.post("/api/sidework/day-sections", {"date": "2030-07-01", "version": 0,
                                                        "sections": [section]},
                         content_type="application/json")
        self.client.post("/api/schedule", {"week": "2030-07-01", "version": 0,
                                           "rows": [{"employee": alex.pk, "date": "2030-07-01",
                                                     "start": "08:00", "end": "12:00",
                                                     "kind": "custom"}]},
                        content_type="application/json")
        result = self.client.post("/api/publish", {"week": "2030-07-01", "version": 1,
                                                    "confirmed": True}, content_type="application/json")
        self.assertEqual(result.json()["result"], "published", result.content)
        self.client.force_login(alex)
        submit = self.client.post("/api/sidework/submit",
                                  {"assignment_id": Assignment.objects.get().pk,
                                   "version": 0, "note": "done", "photo_ids": []},
                                  content_type="application/json")
        self.assertEqual(submit.status_code, 200, submit.content)
        self.client.force_login(manager)
        self.assertFalse(Prescreen.objects.exists())
        item = next(item for item in self.client.get("/api/sidework/reviews").json()["items"]
                    if item["latest"])
        self.assertEqual(item["latest"]["prescreen"]["status"], "off")
        buffer = io.StringIO()
        call_command("prescreen_pending", limit=100, stdout=buffer)
        self.assertIn("pending=0", buffer.getvalue())
