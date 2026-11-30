"""Sidework contracts: templates, idempotent assignment, submissions and manual review."""
from unittest.mock import patch

import base64

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from .models import (Account, Assignment, AssignmentRun, Audit, DaySections, Photo,
                     Review, Schedule, Shift, SideworkSection, Submission, TaskTemplate)
from . import services, sidework


PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


@override_settings(TIME_ZONE="America/New_York", WEEK_START=0)
class SideworkTests(TestCase):
    week = "2026-11-16"
    day = "2026-11-16"

    @classmethod
    def setUpTestData(cls):
        cls.manager = Account.objects.create_user("sw-manager", role="Manager", first_name="Jamie", last_name="Park")
        cls.owner = Account.objects.create_user("sw-owner", role="Owner")
        cls.alex = Account.objects.create_user("sw-alex", role="Employee", first_name="Alex", last_name="Rivera")
        cls.sam = Account.objects.create_user("sw-sam", role="Employee", first_name="Sam", last_name="Lin")

    def setUp(self):
        self.client.force_login(self.manager)

    # -------------------------------------------------------------- helpers
    def post(self, path, payload, actor=None):
        if actor:
            self.client.force_login(actor)
        return self.client.post(path, payload, content_type="application/json")

    def get(self, path, actor=None):
        if actor:
            self.client.force_login(actor)
        return self.client.get(path)

    def section(self, name):
        response = self.post("/api/sidework/sections", {"action": "create", "name": name})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["id"]

    def task(self, section_id, slot, title="Wipe down", standard="Clean all surfaces",
             evidence="Photo of each surface", references=None):
        payload = {"action": "create", "section_id": section_id, "slot": slot, "title": title,
                   "standard": standard, "evidence_requirement": evidence,
                   "reference_photo_ids": references or []}
        response = self.post("/api/sidework/tasks", payload)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["id"]

    def enable(self, section_ids, version=0):
        response = self.post("/api/sidework/day-sections",
                             {"date": self.day, "version": version, "sections": section_ids})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def schedule(self, rows, version=0):
        response = self.post("/api/schedule", {"week": self.week, "version": version, "rows": rows})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["version"]

    def publish(self, version=None):
        return self.post("/api/publish", {"week": self.week, "version": version or self.schedule_version,
                                          "confirmed": True})

    def shift(self, employee, start="08:00", end="20:00"):
        return {"employee": employee.pk, "date": self.day, "start": start, "end": end, "kind": "full"}

    def setup_day(self, sections=("A", "B"), slots=("opening", "closing"), shifts=None):
        ids = [self.section(name) for name in sections]
        for section_id in ids:
            for slot in slots:
                self.task(section_id, slot, title=f"{slot.title()} {section_id}")
        self.enable(ids)
        self.schedule_version = self.schedule(shifts or [self.shift(self.alex), self.shift(self.sam, "10:00", "22:00")])
        result = self.publish()
        self.assertEqual(result.json()["result"], "published", result.content)
        return ids

    def day_data(self, actor=None):
        return self.get("/api/sidework/day?date=" + self.day, actor).json()

    def assignments(self):
        return Assignment.objects.filter(date=self.day).order_by("id")

    def upload(self, actor, kind="evidence", name="photo.png"):
        self.client.force_login(actor)
        image = SimpleUploadedFile(name, PNG_1PX, content_type="image/png")
        response = self.client.post("/api/sidework/photo", {"file": image, "kind": kind})
        self.assertEqual(response.status_code, 200, response.content)
        self.client.force_login(self.manager)
        return response.json()

    def submit(self, employee, assignment, version=0, note="Done", photos=None):
        response = self.post("/api/sidework/submit", {"assignment_id": assignment.pk, "version": version,
                                                      "note": note, "photo_ids": photos or []}, employee)
        self.client.force_login(self.manager)
        return response

    def assignment_for(self, employee, slot=None):
        queryset = self.assignments().filter(employee=employee)
        if slot:
            queryset = queryset.filter(slot=slot)
        return queryset.first()

    # -------------------------------------------------------------- templates
    def test_section_and_task_crud_audit_and_deactivation_history(self):
        section_id = self.section("A")
        task_id = self.task(section_id, "opening", references=[])
        task = TaskTemplate.objects.get(pk=task_id)
        self.assertEqual(task.version, 1)
        renamed = self.post("/api/sidework/sections", {"action": "update", "id": section_id,
                                                        "version": 1, "name": "Dining A"})
        self.assertEqual(renamed.json()["name"], "Dining A")
        updated = self.post("/api/sidework/tasks", {"action": "update", "id": task_id, "version": 1,
                                                     "section_id": section_id, "slot": "opening",
                                                     "title": "Polish", "standard": "New standard",
                                                     "evidence_requirement": "Two photos",
                                                     "reference_photo_ids": []})
        self.assertEqual(updated.json()["version"], 2)
        self.assertEqual(TaskTemplate.objects.get(pk=task_id).standard, "New standard")
        self.enable([section_id])
        self.schedule_version = self.schedule([self.shift(self.alex)])
        self.publish()
        assignment = self.assignments().get()
        self.assertEqual((assignment.standard, assignment.evidence_requirement), ("New standard", "Two photos"))
        # Deactivating the template and section preserves the historical assignment.
        self.post("/api/sidework/tasks", {"action": "deactivate", "id": task_id, "version": 2})
        section = SideworkSection.objects.get(pk=section_id)
        self.post("/api/sidework/sections", {"action": "deactivate", "id": section_id, "version": section.version})
        self.assertFalse(SideworkSection.objects.get(pk=section_id).active)
        self.assertFalse(TaskTemplate.objects.get(pk=task_id).active)
        self.assertEqual(self.assignments().count(), 1)
        self.assertEqual(self.day_data()["assignments"][0]["standard"], "New standard")
        actions = [a.action for a in Audit.objects.order_by("id")]
        self.assertEqual(actions.count("sidework_section_save"), 3)
        self.assertEqual(actions.count("sidework_task_save"), 3)

    def test_day_sections_version_conflict_and_validation(self):
        section_id = self.section("A")
        self.assertEqual(self.enable([section_id])["version"], 1)
        conflict = self.post("/api/sidework/day-sections", {"date": self.day, "version": 0, "sections": []})
        self.assertEqual((conflict.status_code, conflict.json()["error"]), (409, "stale_version"))
        self.assertEqual(list(DaySections.objects.get(date=self.day).sections.values_list("id", flat=True)), [section_id])
        for value in ([999999], ["x"], None, "bad"):
            response = self.post("/api/sidework/day-sections", {"date": self.day, "version": 1, "sections": value})
            self.assertEqual(response.status_code, 400, value)
        self.assertEqual(DaySections.objects.count(), 1)

    def test_invalid_template_inputs(self):
        section_id = self.section("A")
        for payload in [
            {"action": "create", "section_id": section_id, "slot": "night", "title": "x"},
            {"action": "create", "section_id": 999999, "slot": "opening", "title": "x"},
            {"action": "create", "section_id": section_id, "slot": "opening", "title": ""},
            {"action": "update", "id": 999999, "version": 1},
            {"action": "unknown"},
        ]:
            self.assertEqual(self.post("/api/sidework/tasks", payload).status_code, 400, payload)
        self.assertFalse(TaskTemplate.objects.exists())

    # -------------------------------------------------------------- allocation
    def test_two_full_day_employees_each_own_one_section(self):
        self.setup_day()
        rows = list(self.assignments())
        self.assertEqual(len(rows), 4)
        by_section = {}
        for row in rows:
            by_section.setdefault(row.section.name, {"slots": [], "employees": set()})
            by_section[row.section.name]["slots"].append(row.slot)
            by_section[row.section.name]["employees"].add(row.employee_id)
        self.assertEqual(len(by_section), 2)
        for section in by_section.values():
            self.assertEqual(set(section["slots"]), {"opening", "closing"})
            self.assertEqual(len(section["employees"]), 1)
        owners = {next(iter(s["employees"])) for s in by_section.values()}
        self.assertEqual(owners, {self.alex.pk, self.sam.pk})

    def test_early_late_split_by_actual_coverage(self):
        self.setup_day(shifts=[self.shift(self.alex, "08:00", "14:00"),
                               self.shift(self.sam, "16:00", "22:00")])
        for row in self.assignments():
            self.assertEqual(row.employee_id, self.alex.pk if row.slot == "opening" else self.sam.pk)

    def test_insufficient_staff_is_unassigned_then_manually_assigned(self):
        self.setup_day(shifts=[self.shift(self.alex, "08:00", "11:00")])
        pending = [a for a in self.assignments() if a.employee_id is None]
        self.assertEqual(len(pending), 2)
        self.assertTrue(all(a.slot == "closing" for a in pending))
        self.assertTrue(all(a["status"] == "unassigned" for a in self.day_data()["assignments"] if a["employee"] is None))
        target = pending[0]
        response = self.post("/api/sidework/reassign", {"assignment_id": target.pk,
                                                        "employee_id": self.sam.pk, "version": target.version})
        self.assertEqual(response.status_code, 200, response.content)
        target.refresh_from_db()
        self.assertEqual((target.employee_id, target.origin, target.version), (self.sam.pk, "manual", 2))
        self.assertTrue(Audit.objects.filter(action="manual_assign", result="assigned").exists())

    def test_midshift_only_when_task_exists(self):
        ids = self.setup_day()
        self.assertEqual(self.assignments().count(), 4)
        self.assertFalse(self.assignments().filter(slot="midshift").exists())
        self.task(ids[0], "midshift", title="Mid check")
        result = self.post("/api/sidework/assign", {"date": self.day}).json()
        self.assertEqual((result["status"], result["created"], result["reused"]), ("completed", 1, 4))
        self.assertEqual(self.assignments().filter(slot="midshift").count(), 1)

    def test_repeated_publish_and_refresh_preserve_adjustments_and_submissions(self):
        self.setup_day()
        target = self.assignment_for(self.alex)
        other = self.assignment_for(self.sam)
        self.post("/api/sidework/reassign", {"assignment_id": target.pk,
                                             "employee_id": self.sam.pk, "version": 1})
        self.submit(self.sam, other, version=0, note="first")
        baseline = {a.pk: (a.employee_id, a.version) for a in self.assignments()}
        for _ in range(3):
            self.assertEqual(self.publish().json()["result"], "already_published")
            self.assertEqual(self.get("/api/sidework/day?date=" + self.day).status_code, 200)
        self.assertEqual({a.pk: (a.employee_id, a.version) for a in self.assignments()}, baseline)
        self.assertEqual(self.assignments().count(), 4)
        self.assertEqual(Submission.objects.count(), 1)
        self.assertEqual(Submission.objects.get().note, "first")
        self.assertEqual(AssignmentRun.objects.count(), 1)

    def test_generation_failure_does_not_invalidate_publication_and_retry_succeeds(self):
        section_id = self.section("A")
        self.task(section_id, "opening")
        self.enable([section_id])
        self.schedule_version = self.schedule([self.shift(self.alex)])
        with patch("schedule.sidework.build_plan", side_effect=RuntimeError("plan failed")):
            response = self.publish()
        self.assertEqual(response.json()["result"], "published")
        self.assertEqual(Shift.objects.count(), 1)
        self.assertEqual(AssignmentRun.objects.get().status, "failed")
        self.assertIn("plan failed", AssignmentRun.objects.get().error)
        self.client.force_login(self.alex)
        self.assertEqual(len(self.get("/api/shifts?week=" + self.week).json()["rows"]), 1)
        self.client.force_login(self.manager)
        retry = self.post("/api/sidework/assign", {"date": self.day})
        self.assertEqual(retry.json()["status"], "completed")
        self.assertEqual(self.assignments().count(), 1)
        self.assertEqual(AssignmentRun.objects.get().status, "completed")
        self.assertTrue(Audit.objects.filter(action="sidework_assign", result="failed").exists())

    def test_process_interruption_recovers_on_repeated_publish(self):
        section_id = self.section("A")
        self.task(section_id, "closing")
        self.enable([section_id])
        self.schedule_version = self.schedule([self.shift(self.alex)])
        # Simulate a crash between the publish commit and generation.
        with patch("schedule.sidework.after_publish", return_value={}):
            self.assertEqual(self.publish().json()["result"], "published")
        self.assertFalse(AssignmentRun.objects.exists())
        self.assertTrue(self.day_data()["needs_assignment"])
        self.assertEqual(self.get("/api/shifts?week=" + self.week, self.alex).json()["rows"][0]["employee"], self.alex.pk)
        self.client.force_login(self.manager)
        repeated = self.publish()
        self.assertEqual(repeated.json()["result"], "already_published")
        self.assertEqual(self.assignments().count(), 1)
        self.assertFalse(self.day_data()["needs_assignment"])

    def test_explicit_recovery_after_interruption(self):
        section_id = self.section("A")
        self.task(section_id, "opening")
        self.enable([section_id])
        self.schedule_version = self.schedule([self.shift(self.alex)])
        with patch("schedule.sidework.after_publish", return_value={}):
            self.publish()
        self.assertTrue(self.day_data()["needs_assignment"])
        self.assertEqual(self.post("/api/sidework/assign", {"date": self.day}).json()["created"], 1)
        self.assertEqual(self.post("/api/sidework/assign", {"date": self.day}).json()["created"], 0)
        self.assertEqual(self.assignments().count(), 1)

    # -------------------------------------------------------------- submissions
    def test_submit_redo_stale_review_and_approval(self):
        self.setup_day()
        assignment = self.assignment_for(self.alex)
        photo = self.upload(self.alex)["id"]
        first = self.submit(self.alex, assignment, note="first try", photos=[photo])
        self.assertEqual(first.json()["latest"]["version"], 1)
        self.assertEqual(first.json()["status"], "submitted")
        returned = self.post("/api/sidework/review", {"submission_id": Submission.objects.get().pk,
                                                       "version": 1, "decision": "returned", "reason": "Needs close-up"})
        self.assertEqual(returned.json()["status"], "returned")
        redo = self.submit(self.alex, assignment, version=1, note="second try")
        self.assertEqual(redo.json()["latest"]["version"], 2)
        old = self.post("/api/sidework/review", {"submission_id": Submission.objects.order_by("id").first().pk,
                                                  "version": 1, "decision": "approved", "reason": ""})
        self.assertEqual((old.status_code, old.json()["error"]), (409, "stale_submission"))
        self.assertFalse(Review.objects.filter(decision="approved").exists())
        self.post("/api/sidework/review", {"submission_id": Submission.objects.order_by("id").last().pk,
                                            "version": 2, "decision": "approved", "reason": ""})
        mine = self.get("/api/sidework/mine", self.alex).json()["assignments"]
        self.assertEqual(next(a for a in mine if a["id"] == assignment.pk)["status"], "approved")
        self.assertEqual(self.submit(self.alex, assignment, version=2).json()["error"], "approved_locked")
        actions = [a.action for a in Audit.objects.order_by("id")]
        self.assertIn("sidework_submit", actions)
        self.assertIn("sidework_redo", actions)
        self.assertIn("sidework_review", actions)

    def test_submission_version_conflict_and_photo_binding(self):
        self.setup_day()
        assignment = self.assignment_for(self.alex)
        self.assertEqual(self.submit(self.alex, assignment, version=1).status_code, 409)
        self.assertFalse(Submission.objects.exists())
        photo = self.upload(self.sam)["id"]
        response = self.submit(self.alex, assignment, photos=[photo])
        self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_photo"))
        self.assertFalse(Submission.objects.exists())
        self.assertIsNone(Photo.objects.get(pk=photo).submission_id)

    def test_reassign_locked_after_submission(self):
        self.setup_day()
        assignment = self.assignment_for(self.alex)
        self.submit(self.alex, assignment)
        before = Audit.objects.count()
        response = self.post("/api/sidework/reassign", {"assignment_id": assignment.pk,
                                                        "employee_id": self.sam.pk, "version": 1})
        self.assertEqual((response.status_code, response.json()["error"]), (409, "submitted_locked"))
        assignment.refresh_from_db()
        self.assertEqual(assignment.employee_id, self.alex.pk)
        self.assertEqual(Audit.objects.count(), before)

    def test_review_requires_reason_and_rejects_bad_versions(self):
        self.setup_day()
        assignment = self.assignment_for(self.alex)
        self.submit(self.alex, assignment)
        submission = Submission.objects.get()
        for payload in [
            {"submission_id": submission.pk, "version": 1, "decision": "returned", "reason": ""},
            {"submission_id": submission.pk, "version": 1, "decision": "maybe", "reason": ""},
        ]:
            self.assertEqual(self.post("/api/sidework/review", payload).status_code, 400, payload)
        self.assertEqual(self.post("/api/sidework/review", {"submission_id": submission.pk,
                                                            "version": 0, "decision": "approved"}).status_code, 409)
        self.assertFalse(Review.objects.exists())
        self.assertEqual(self.post("/api/sidework/review", {"submission_id": submission.pk,
                                                            "version": 1, "decision": "approved",
                                                            "reason": ""}).status_code, 200)
        self.assertEqual(self.post("/api/sidework/review", {"submission_id": submission.pk,
                                                            "version": 1, "decision": "approved"}).status_code, 409)

    # -------------------------------------------------------------- permissions
    def test_employee_sees_only_own_tasks_submissions_and_photos(self):
        self.setup_day()
        mine = self.assignments().filter(employee=self.alex).first()
        theirs = self.assignments().filter(employee=self.sam).first()
        self.submit(self.alex, mine, note="private note", photos=[self.upload(self.alex)["id"]])
        photo = Photo.objects.get(kind="evidence")
        alex_view = self.get("/api/sidework/mine", self.alex).json()
        self.assertEqual(len(alex_view["assignments"]), 2)
        self.assertTrue(all(a["employee"] == self.alex.pk for a in alex_view["assignments"]))
        self.assertTrue(all("private note" not in str(a) for a in self.get("/api/sidework/mine", self.sam).json()["assignments"]))
        self.assertEqual(self.get(f"/api/sidework/photo/{photo.pk}", self.sam).status_code, 404)
        self.assertEqual(self.get(f"/api/sidework/photo/{photo.pk}", self.alex).status_code, 200)
        self.assertEqual(self.get(f"/api/sidework/photo/{photo.pk}", self.owner).status_code, 200)
        self.assertEqual(self.submit(self.sam, mine).status_code, 404)
        self.assertEqual(self.post("/api/sidework/review", {"submission_id": Submission.objects.get().pk,
                                                            "version": 1, "decision": "approved"}, self.sam).status_code, 403)
        self.assertEqual(self.post("/api/sidework/reassign", {"assignment_id": theirs.pk,
                                                              "employee_id": self.alex.pk, "version": 1}, self.sam).status_code, 403)
        self.assertEqual(self.get("/api/sidework/day?date=" + self.day, self.alex).status_code, 403)
        self.assertEqual(self.get("/api/sidework/reviews", self.alex).status_code, 403)
        self.assertEqual(self.get("/api/sidework/templates", self.alex).status_code, 403)

    def test_owner_manages_sidework_like_manager_and_employees_cannot(self):
        self.setup_day()
        self.assertEqual(self.get("/api/sidework/day?date=" + self.day, self.owner).status_code, 200)
        self.assertEqual(self.get("/api/sidework/reviews", self.owner).status_code, 200)
        section_id = self.section("C")
        self.assertEqual(self.post("/api/sidework/tasks", {"action": "create", "section_id": section_id, "slot": "opening", "title": "Owner task", "standard": "", "evidence_requirement": "", "reference_photo_ids": []}, self.owner).status_code, 200)
        self.assertEqual(self.post("/api/sidework/day-sections", {"date": self.day, "version": self.get("/api/sidework/day?date=" + self.day, self.owner).json()["day_version"], "sections": []}, self.owner).status_code, 200)
        assignment = self.assignment_for(self.alex, "opening")
        self.assertEqual(self.submit(self.alex, assignment).status_code, 200)
        submission = Submission.objects.get(assignment=assignment)
        self.assertEqual(self.post("/api/sidework/review", {"submission_id": submission.pk, "version": 1, "decision": "approved"}, self.owner).status_code, 200)
        for path, payload in [
            ("/api/sidework/sections", {"action": "create", "name": "E"}),
            ("/api/sidework/assign", {"date": self.day}),
            ("/api/sidework/reassign", {"assignment_id": assignment.pk, "employee_id": self.sam.pk, "version": assignment.version}),
        ]:
            response = self.post(path, payload, self.alex)
            self.assertEqual(response.status_code, 403, path)
        self.assertEqual(self.post("/api/sidework/submit", {"assignment_id": assignment.pk, "version": 0}, self.owner).status_code, 403)

    def test_owner_and_manager_can_delete_unused_rows_but_not_used_ones(self):
        self.setup_day()
        section_id = self.section("D")
        task_id = self.task(section_id, "opening", title="Temporary")
        response = self.post("/api/sidework/tasks", {"action": "delete", "id": task_id, "version": TaskTemplate.objects.get(pk=task_id).version}, self.owner)
        self.assertEqual((response.status_code, response.json().get("deleted")), (200, True))
        self.assertFalse(TaskTemplate.objects.filter(pk=task_id).exists())
        section_id = self.section("F")
        response = self.post("/api/sidework/sections", {"action": "delete", "id": section_id, "version": SideworkSection.objects.get(pk=section_id).version}, self.manager)
        self.assertEqual(response.status_code, 200, response.content)
        used = self.assignment_for(self.alex, "opening")
        response = self.post("/api/sidework/tasks", {"action": "delete", "id": used.template_id, "version": used.template.version}, self.manager)
        self.assertEqual((response.status_code, response.json()["error"]), (409, "has_history"))
        self.assertTrue(TaskTemplate.objects.filter(pk=used.template_id).exists())
        self.assertTrue(Audit.objects.filter(action="sidework_task_save", result="deleted").exists())

    def test_anonymous_and_inactive_accounts_denied(self):
        section_id = self.section("A")
        self.client.logout()
        for path in ("/api/sidework/day?date=" + self.day, "/api/sidework/mine", "/api/sidework/reviews"):
            self.assertEqual(self.get(path).status_code, 401)
        self.assertEqual(self.post("/api/sidework/sections", {"action": "create", "name": "x"}).status_code, 401)
        self.client.force_login(self.manager)
        Account.objects.filter(pk=self.manager.pk).update(is_active=False)
        self.assertEqual(self.get("/api/sidework/templates").status_code, 401)

    def test_csrf_and_methods(self):
        self.setup_day()
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.manager)
        payload = {"date": self.day, "version": 1, "sections": []}
        self.assertEqual(secure.post("/api/sidework/day-sections", payload, content_type="application/json").status_code, 403)
        token = secure.get("/profile/").wsgi_request.COOKIES.get("csrftoken")
        token = secure.cookies["csrftoken"].value if "csrftoken" in secure.cookies else token
        self.assertEqual(secure.post("/api/sidework/day-sections", payload, content_type="application/json",
                                     HTTP_X_CSRFTOKEN=token).status_code, 200)
        for path in ("/api/sidework/sections", "/api/sidework/assign", "/api/sidework/review"):
            self.assertEqual(self.get(path).status_code, 405, path)
        for body in ("{", "[]", "null"):
            self.assertEqual(self.client.post("/api/sidework/sections", body, content_type="application/json").status_code, 400)

    # -------------------------------------------------------------- failures
    def test_audit_failure_rolls_back_submission_and_review(self):
        self.setup_day()
        assignment = self.assignment_for(self.alex)
        photo = self.upload(self.alex)["id"]
        with patch("schedule.sidework.audit", side_effect=RuntimeError("audit failed")):
            with self.assertRaises(RuntimeError):
                self.submit(self.alex, assignment, photos=[photo])
        self.assertFalse(Submission.objects.exists())
        self.assertIsNone(Photo.objects.get(pk=photo).submission_id)
        self.submit(self.alex, assignment, photos=[photo])
        submission = Submission.objects.get()
        with patch("schedule.sidework.audit", side_effect=RuntimeError("audit failed")):
            with self.assertRaises(RuntimeError):
                self.post("/api/sidework/review", {"submission_id": submission.pk,
                                                   "version": 1, "decision": "approved"})
        self.assertFalse(Review.objects.exists())
        self.assertEqual(Submission.objects.count(), 1)

    def test_all_assignment_writes_record_actor_and_result(self):
        self.setup_day()
        assignment = self.assignment_for(self.alex)
        self.post("/api/sidework/reassign", {"assignment_id": assignment.pk,
                                             "employee_id": self.sam.pk, "version": 1})
        other = self.assignments().exclude(pk=assignment.pk).first()
        self.submit(other.employee, other)
        submission = Submission.objects.get()
        self.post("/api/sidework/review", {"submission_id": submission.pk,
                                           "version": 1, "decision": "returned", "reason": "Again"})
        records = Audit.objects.filter(action__startswith="sidework_").order_by("id")
        self.assertTrue(records.exists())
        for record in records:
            self.assertEqual(record.role, "Employee" if record.action == "sidework_submit" else "Manager")
            self.assertEqual(record.actor_id, record.actor.pk)
            self.assertTrue(record.result)

    def test_photo_policy_required_blocks_photo_less_submission_and_optional_allows_it(self):
        self.setup_day()
        required = self.assignment_for(self.alex, "opening")
        optional = self.assignment_for(self.sam, "opening")
        self.assertEqual(required.photo_policy, "optional")
        Assignment.objects.filter(pk=required.pk).update(photo_policy="required")
        required.refresh_from_db()
        response = self.submit(self.alex, required, note="no photo")
        self.assertEqual((response.status_code, response.json()["error"]), (400, "photo_required"))
        self.assertFalse(Submission.objects.filter(assignment=required).exists())
        photo = self.upload(self.alex)["id"]
        self.assertEqual(self.submit(self.alex, required, note="with photo", photos=[photo]).status_code, 200)
        self.assertEqual(self.submit(self.sam, optional, note="note only").status_code, 200)
        invalid = self.post("/api/sidework/tasks", {"action": "create", "section_id": self.section("A"),
                                                    "slot": "closing", "title": "Bad", "standard": "",
                                                    "evidence_requirement": "", "reference_photo_ids": [],
                                                    "photo_policy": "maybe"})
        self.assertEqual((invalid.status_code, invalid.json()["error"]), (400, "invalid_photo_policy"))

    def test_mine_only_lists_days_the_employee_actually_works(self):
        from datetime import date as date_cls, timedelta as timedelta_cls
        self.setup_day()
        source = self.assignment_for(self.alex, "opening")
        stray_day = str(date_cls.fromisoformat(self.week) + timedelta_cls(days=7))
        stray = Assignment.objects.create(
            date=stray_day, template=source.template, section=source.section,
            section_name=source.section_name, slot="opening", title=source.title,
            standard=source.standard, evidence_requirement=source.evidence_requirement,
            reference_photo_ids=[], employee=self.alex, origin="manual", version=1)
        mine = self.get("/api/sidework/mine", self.alex).json()["assignments"]
        self.assertTrue(mine and all(a["date"] == self.day for a in mine))
        self.assertNotIn(stray.pk, [a["id"] for a in mine])
        # The manager still tracks the stray day in the day view.
        day = self.get("/api/sidework/day?date=" + stray_day, self.manager).json()["assignments"]
        self.assertIn(stray.pk, [a["id"] for a in day])
        # Publish a schedule that covers the stray day; the employee now sees it.
        self.post("/api/schedule", {"week": stray_day, "version": 0, "rows": [
            {"employee": self.alex.pk, "date": stray_day, "start": "08:00", "end": "20:00", "kind": "full"}]})
        self.post("/api/publish", {"week": stray_day, "version": 1, "confirmed": True})
        mine = self.get("/api/sidework/mine", self.alex).json()["assignments"]
        self.assertIn(stray.pk, [a["id"] for a in mine])
        self.assertEqual([a["date"] for a in mine if a["id"] == stray.pk], [stray_day])

    def test_mine_lists_opening_before_closing_on_the_same_day(self):
        self.setup_day()
        mine = self.get("/api/sidework/mine", self.alex).json()["assignments"]
        slots = [a["slot"] for a in mine if a["date"] == self.day]
        self.assertEqual(slots, ["opening", "closing"])

    def test_copy_day_sections_from_a_configured_day(self):
        from datetime import date as date_cls, timedelta as timedelta_cls
        self.setup_day(sections=("A", "B"))
        target = str(date_cls.fromisoformat(self.day) + timedelta_cls(days=7))
        # Source day has no saved configuration yet.
        self.assertEqual(self.post("/api/sidework/day-sections", {"date": target, "version": 0,
                                                                 "copy_from": "2026-12-25"}).json()["error"], "source_not_configured")
        response = self.post("/api/sidework/day-sections", {"date": target, "version": 0, "copy_from": self.day})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["sections"],
                         list(DaySections.objects.get(date=self.day).sections.values_list("id", flat=True)))
        self.assertTrue(Audit.objects.filter(action="sidework_day_sections", result="copied",
                                             details__source=self.day).exists())
        # A stale version on the target still conflicts.
        self.assertEqual(self.post("/api/sidework/day-sections", {"date": target, "version": 0,
                                                                  "copy_from": self.day}).json()["error"], "stale_version")

    def test_multiple_tasks_per_section_and_slot(self):
        section_id = self.section("A")
        first = self.task(section_id, "opening", title="First opening task")
        second = self.task(section_id, "opening", title="Second opening task")
        self.assertNotEqual(first, second)
        self.enable([section_id])
        self.schedule_version = self.schedule([self.shift(self.alex), self.shift(self.sam, "10:00", "22:00")])
        result = self.publish()
        self.assertEqual(result.json()["result"], "published", result.content)
        opening = self.assignments().filter(slot="opening")
        self.assertEqual(opening.count(), 2)
        # One generation run assigns both tasks of the slot to the same person;
        # the pick between the two full-day employees is balanced random.
        self.assertEqual(len({a.employee_id for a in opening}), 1)

    def test_employee_checklists_badge_marks_seen_on_page_open(self):
        self.setup_day()
        client = Client(); client.force_login(self.alex)
        home = client.get("/").content.decode()
        self.assertIn('<span class="nav-badge">2</span>', home)  # opening + closing, both unseen
        client.get("/my-sidework/")
        self.alex.refresh_from_db()
        self.assertIsNotNone(self.alex.checklists_seen_at)
        home = client.get("/").content.decode()
        self.assertNotIn("nav-badge", home.split("My checklists")[1].split("</a>")[0])
        # A freshly created assignment on a worked day raises the badge again.
        section = SideworkSection.objects.first()
        task = TaskTemplate.objects.create(section=section, slot="closing", title="Extra closing")
        Assignment.objects.create(date=self.day, template=task, section=section, section_name=section.name,
                                  slot="closing", title=task.title, standard="", evidence_requirement="",
                                  reference_photo_ids=[], employee=self.alex, origin="manual", version=1)
        home = client.get("/").content.decode()
        self.assertIn('<span class="nav-badge">1</span>', home)
        # Tasks on days without a published shift never raise the badge.
        Assignment.objects.create(date="2026-11-25", template=TaskTemplate.objects.first(),
                                  section=SideworkSection.objects.first(), section_name="X", slot="opening",
                                  title="t", standard="", evidence_requirement="", reference_photo_ids=[],
                                  employee=self.alex, origin="manual", version=1)
        self.assertEqual(home.count("nav-badge"), 1)

    def test_upload_rejects_signature_only_image_files(self):
        client = Client(); client.force_login(self.alex)
        fake = SimpleUploadedFile("fake.png", b"\x89PNG\r\n\x1a\nnot-a-real-image", content_type="image/png")
        response = client.post("/api/sidework/photo", {"file": fake, "kind": "evidence"})
        self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_photo"))
        self.assertFalse(Photo.objects.exists())

    def test_purge_photos_removes_only_old_evidence(self):
        from datetime import timedelta
        from django.core.files.storage import default_storage
        from django.utils import timezone
        from django.core.management import call_command
        import io as _io
        active = self.upload(self.alex)  # fresh evidence photo
        old_evidence = Photo.objects.create(file=default_storage.save("sidework/evidence/old-evidence.png", SimpleUploadedFile("old.png", PNG_1PX, content_type="image/png")), kind="evidence", content_type="image/png", name="old.png", size=len(PNG_1PX), uploader=self.alex)
        old_reference = Photo.objects.create(file=default_storage.save("sidework/reference/old-reference.png", SimpleUploadedFile("old.png", PNG_1PX, content_type="image/png")), kind="reference", content_type="image/png", name="old.png", size=len(PNG_1PX), uploader=self.manager)
        Photo.objects.filter(pk__in=[old_evidence.pk, old_reference.pk]).update(created_at=timezone.now() - timedelta(days=91))
        buffer = _io.StringIO()
        # Files are deleted on commit only; TestCase wraps everything in a
        # transaction, so execute the callbacks the production commit would run.
        with self.captureOnCommitCallbacks(execute=True):
            call_command("purge_photos", stdout=buffer)
        self.assertIn("Purged 1", buffer.getvalue())
        self.assertFalse(Photo.objects.filter(pk=old_evidence.pk).exists())
        self.assertFalse(default_storage.exists(old_evidence.file.name))
        self.assertTrue(Photo.objects.filter(pk=old_reference.pk).exists())
        self.assertTrue(Photo.objects.filter(pk=active["id"]).exists())
        self.assertTrue(Audit.objects.filter(action="photo_purge", result="purged").exists())
        default_storage.delete(old_reference.file.name)

    def test_day_mine_reviews_query_counts_stay_constant(self):
        """Batch serializers: query counts must not grow with data volume."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        self.setup_day()
        first = self.assignment_for(self.alex, "opening")
        self.submit(self.alex, first, photos=[self.upload(self.alex)["id"]])
        probes = {
            "day": (lambda: sidework.day_data(self.manager, self.day), 12),
            "mine": (lambda: sidework.mine_data(self.alex), 8),
            "reviews": (lambda: sidework.reviews_data(self.manager), 7),
        }
        measured = {}
        for name, (probe, ceiling) in probes.items():
            with CaptureQueriesContext(connection) as ctx:
                probe()
            measured[name] = len(ctx)
            self.assertLessEqual(measured[name], ceiling, (name, ctx.captured_queries))
        # Grow the data set: a whole extra section, its assignments, and more
        # submissions with photos must not move the query counts at all.
        section_id = self.section("C")
        for slot in ("opening", "closing"):
            self.task(section_id, slot, title=f"C {slot}")
        current = self.get("/api/sidework/day?date=" + self.day).json()
        self.post("/api/sidework/day-sections", {"date": self.day, "version": current["day_version"],
                                                 "sections": current["enabled"] + [section_id]})
        self.post("/api/sidework/assign", {"date": self.day})
        second = self.assignments().filter(slot="opening").exclude(pk=first.pk).first()
        self.submit(self.alex, second, photos=[self.upload(self.alex)["id"]])
        self.assertNumQueries(measured["day"], sidework.day_data, self.manager, self.day)
        self.assertNumQueries(measured["mine"], sidework.mine_data, self.alex)
        self.assertNumQueries(measured["reviews"], sidework.reviews_data, self.manager)
