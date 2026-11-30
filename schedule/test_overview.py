"""Owner Overview contracts: landing, todo items, scheduled hours, audit listing, reminders."""
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import TestCase, override_settings

from .models import (Account, Assignment, AssignmentRun, Audit, Reminder, Review,
                     Shift, SideworkSection, Submission, TaskTemplate)
from . import sidework


@override_settings(TIME_ZONE="America/New_York", WEEK_START=0)
class OverviewTests(TestCase):
    week = "2030-03-04"
    week_end = "2030-03-10"
    day1 = "2030-03-04"
    day2 = "2030-03-05"
    week2 = "2030-03-11"
    empty_week = "2030-03-18"
    password = "pw-2030-03"
    stamp = datetime(2030, 3, 4, 12, 0, tzinfo=ZoneInfo("America/New_York"))

    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create_user("ov-owner", role="Owner", first_name="Morgan", last_name="Chen")
        cls.manager = Account.objects.create_user("ov-manager", role="Manager", first_name="Jamie", last_name="Park")
        cls.manager2 = Account.objects.create_user("ov-manager2", role="Manager", first_name="Rae", last_name="Kim")
        cls.alex = Account.objects.create_user("ov-alex", role="Employee", first_name="Alex", last_name="Rivera")
        cls.sam = Account.objects.create_user("ov-sam", role="Employee", first_name="Sam", last_name="Lin")
        for person in (cls.owner, cls.manager, cls.manager2, cls.alex, cls.sam):
            person.set_password(cls.password)
            person.save(update_fields=["password"])

    def setUp(self):
        self.client.force_login(self.owner)

    # -------------------------------------------------------------- helpers
    def post(self, path, payload, actor=None, anonymous=False):
        if anonymous:
            self.client.logout()
        elif actor is not None:
            self.client.force_login(actor)
        response = self.client.post(path, payload, content_type="application/json")
        if not anonymous:
            self.client.force_login(self.owner)
        return response

    def get(self, path, actor=None, anonymous=False):
        if anonymous:
            self.client.logout()
        elif actor is not None:
            self.client.force_login(actor)
        response = self.client.get(path)
        if not anonymous:
            self.client.force_login(self.owner)
        return response

    def section(self, name, actor=None):
        actor = actor or self.manager
        response = self.post("/api/sidework/sections", {"action": "create", "name": name}, actor)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["id"]

    def task(self, section_id, slot, actor=None):
        actor = actor or self.manager
        payload = {"action": "create", "section_id": section_id, "slot": slot,
                   "title": f"{slot} {section_id}", "standard": "Do it well",
                   "evidence_requirement": "Photo", "reference_photo_ids": []}
        response = self.post("/api/sidework/tasks", payload, actor)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["id"]

    def enable(self, day, sections):
        response = self.post("/api/sidework/day-sections", {"date": day, "version": 0, "sections": sections},
                             self.manager)
        self.assertEqual(response.status_code, 200, response.content)

    def publish_week(self, week, rows):
        response = self.post("/api/schedule", {"week": week, "version": 0, "rows": rows}, self.manager)
        self.assertEqual(response.status_code, 200, response.content)
        version = response.json()["version"]
        result = self.post("/api/publish", {"week": week, "version": version, "confirmed": True}, self.manager)
        self.assertEqual(result.json()["result"], "published", result.content)
        return result.json()

    def shift(self, employee, day, start="08:00", end="11:00", kind="custom"):
        return {"employee": employee.pk, "date": day, "start": start, "end": end, "kind": kind}

    def submit(self, assignment, employee, note="done"):
        response = self.post("/api/sidework/submit", {"assignment_id": assignment.pk, "version": 0,
                                                       "note": note, "photo_ids": []}, employee)
        self.assertEqual(response.status_code, 200, response.content)
        return Submission.objects.get(assignment=assignment)

    def summary(self, start, end, actor=None):
        response = self.get(f"/api/overview/summary?from={start}&to={end}", actor)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def remind(self, manager, item_type, item_id, actor=None):
        return self.post("/api/overview/remind", {"manager_id": manager.pk, "item_type": item_type,
                                                   "item_id": item_id}, actor or self.owner)

    def pending_fixture(self):
        """One day with an unassigned Closing, a returned Opening and a submitted Opening."""
        section_a = self.section("A")
        self.task(section_a, "opening")
        self.task(section_a, "closing")
        section_b = self.section("B")
        self.task(section_b, "opening")
        self.enable(self.day1, [section_a, section_b])
        self.publish_week(self.week, [self.shift(self.alex, self.day1)])
        opening_a = Assignment.objects.get(date=self.day1, section_id=section_a, slot="opening")
        opening_b = Assignment.objects.get(date=self.day1, section_id=section_b, slot="opening")
        closing_a = Assignment.objects.get(date=self.day1, section_id=section_a, slot="closing")
        self.assertIsNone(closing_a.employee_id)
        submission = self.submit(opening_a, self.alex)
        self.post("/api/sidework/review", {"submission_id": submission.pk, "version": 1,
                                           "decision": "returned", "reason": "Closer photo"}, self.manager)
        self.submit(opening_b, self.alex)
        return {"section_a": section_a, "section_b": section_b,
                "opening_a": opening_a, "opening_b": opening_b, "closing_a": closing_a}

    def restamp(self, queryset):
        queryset.update(at=self.stamp)

    # -------------------------------------------------------------- landing and pages
    def test_landing_pages_and_role_redirects(self):
        self.client.logout()
        response = self.client.post("/login/", {"username": "ov-owner", "password": self.password})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/overview/")
        self.client.logout()
        self.assertEqual(self.client.post("/login/", {"username": "ov-manager", "password": self.password})["Location"], "/")
        self.client.logout()
        self.assertEqual(self.client.post("/login/", {"username": "ov-alex", "password": self.password})["Location"], "/")
        # An already-authenticated owner reopening /login/ is sent to the default page.
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/login/")["Location"], "/overview/")
        self.assertEqual(self.get("/").status_code, 200)
        page = self.get("/overview/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Overview")
        self.assertContains(page, "Scheduled hours")
        self.assertContains(page, 'href="/sidework/"')
        self.assertEqual(self.get("/overview/", self.manager).status_code, 302)
        self.assertEqual(self.get("/overview/", self.alex).status_code, 302)
        response = self.get("/overview/", anonymous=True)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])
        page = self.get("/reminders/", self.manager)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Reminders")
        self.assertContains(self.get("/", self.manager), 'href="/reminders/"')
        self.assertEqual(self.get("/reminders/", self.owner).status_code, 302)
        self.assertEqual(self.get("/reminders/", self.alex).status_code, 302)

    def test_overview_api_permissions(self):
        query = f"?from={self.week}&to={self.week}"
        for actor in (self.manager, self.alex):
            self.assertEqual(self.get("/api/overview/summary" + query, actor).status_code, 403)
            self.assertEqual(self.get("/api/overview/audit" + query, actor).status_code, 403)
            self.assertEqual(self.remind(self.manager, "assignment", 1, actor).status_code, 403)
        self.assertEqual(self.get("/api/overview/summary" + query, anonymous=True).status_code, 401)
        self.assertEqual(self.get("/api/overview/audit" + query, anonymous=True).status_code, 401)
        self.assertEqual(self.post("/api/overview/remind", {"manager_id": self.manager.pk,
                                                           "item_type": "assignment", "item_id": 1},
                                  anonymous=True).status_code, 401)
        self.assertEqual(self.get("/api/reminders", self.owner).status_code, 403)
        self.assertEqual(self.get("/api/reminders", self.alex).status_code, 403)
        self.assertEqual(self.get("/api/reminders", anonymous=True).status_code, 401)
        self.assertEqual(self.get("/api/reminders", self.manager).status_code, 200)
        self.assertEqual(self.post("/api/reminders/read", {"id": 1}, self.alex).status_code, 403)
        self.assertEqual(self.post("/api/reminders/read", {"id": 1}, self.owner).status_code, 403)
        for path in ("/api/overview/summary", "/api/overview/audit"):
            self.assertEqual(self.client.post(path + query).status_code, 405)
        self.assertEqual(self.get("/api/overview/remind").status_code, 405)

    # -------------------------------------------------------------- todo
    def test_todo_groups_links_and_range(self):
        section_a = self.section("A")
        self.task(section_a, "opening")
        self.task(section_a, "closing")
        section_b = self.section("B")
        self.task(section_b, "opening")
        self.enable(self.day1, [section_a, section_b])
        self.enable(self.day2, [section_a, section_b])
        # Real generation failure on publication leaves both days without assignments.
        with patch("schedule.sidework.build_plan", side_effect=RuntimeError("boom")):
            self.publish_week(self.week, [self.shift(self.alex, self.day1), self.shift(self.alex, self.day2)])
        self.assertEqual(AssignmentRun.objects.get(date=self.day1).status, "failed")
        self.assertEqual(AssignmentRun.objects.get(date=self.day2).status, "failed")
        # Explicit recovery only for day 1; day 2 stays failed with no assignments.
        response = self.post("/api/sidework/assign", {"date": self.day1}, self.manager)
        self.assertEqual(response.json()["status"], "completed", response.content)
        self.assertEqual(AssignmentRun.objects.get(date=self.day2).status, "failed")
        opening_a = Assignment.objects.get(date=self.day1, section_id=section_a, slot="opening")
        opening_b = Assignment.objects.get(date=self.day1, section_id=section_b, slot="opening")
        submission = self.submit(opening_a, self.alex)
        self.post("/api/sidework/review", {"submission_id": submission.pk, "version": 1,
                                           "decision": "returned", "reason": "Closer photo"}, self.manager)
        self.submit(opening_b, self.alex)

        todo = self.summary(self.day1, self.day2)["todo"]
        self.assertEqual((todo["unassigned"]["total"], todo["failed"]["total"],
                          todo["submitted"]["total"], todo["returned"]["total"]), (1, 1, 1, 1))
        unassigned = todo["unassigned"]["items"][0]
        self.assertEqual(unassigned["status"], "unassigned")
        self.assertEqual(unassigned["link"], f"/sidework/?date={self.day1}")
        self.assertIn("A", unassigned["label"])
        submitted = todo["submitted"]["items"][0]
        self.assertEqual(submitted["key"], f"assignment:{opening_b.pk}")
        self.assertEqual(submitted["link"], f"/reviews/?assignment={opening_b.pk}")
        returned = todo["returned"]["items"][0]
        self.assertEqual(returned["key"], f"assignment:{opening_a.pk}")
        self.assertEqual(returned["employee_name"], "Alex Rivera")
        failed = todo["failed"]["items"][0]
        self.assertEqual(failed["link"], f"/sidework/?date={self.day2}")
        self.assertIn("boom", failed["label"])
        # Every linked page is one the Owner may actually open.
        self.assertEqual(self.get(f"/sidework/?date={self.day1}").status_code, 200)
        self.assertEqual(self.get(returned["link"]).status_code, 200)

        only_day2 = self.summary(self.day2, self.day2)["todo"]
        self.assertEqual((only_day2["unassigned"]["total"], only_day2["submitted"]["total"],
                          only_day2["returned"]["total"]), (0, 0, 0))
        self.assertEqual(only_day2["failed"]["total"], 1)
        empty = self.summary(self.empty_week, self.empty_week)["todo"]
        self.assertEqual(sum(group["total"] for group in empty.values()), 0)

    def test_todo_range_validation(self):
        self.assertEqual(self.get(f"/api/overview/summary?from={self.day2}&to={self.day1}").status_code, 400)
        self.assertEqual(self.get(f"/api/overview/summary?from={self.day1}&to={self.day1}").status_code, 200)
        self.assertEqual(self.get("/api/overview/summary?from=2030-01-01&to=2030-03-05").status_code, 400)
        # No range given: the current operating week is used as the default.
        self.assertEqual(self.get("/api/overview/summary").status_code, 200)
        self.assertEqual(self.get("/api/overview/summary?from=bad&to=bad2").status_code, 400)
        self.assertEqual(self.get(f"/api/overview/summary?from={self.day1}").status_code, 400)

    def test_todo_shows_existing_reminders_and_managers(self):
        fixture = self.pending_fixture()
        data = self.summary(self.day1, self.day1)
        self.assertEqual([m["name"] for m in data["managers"]], ["Jamie Park", "Rae Kim"])
        self.assertEqual(data["todo"]["returned"]["items"][0]["reminded"], [])
        self.remind(self.manager, "assignment", fixture["opening_a"].pk)
        self.remind(self.manager2, "assignment", fixture["opening_a"].pk)
        Account.objects.filter(pk=self.manager2.pk).update(is_active=False)
        data = self.summary(self.day1, self.day1)
        self.assertEqual([m["name"] for m in data["managers"]], ["Jamie Park"])
        reminded = data["todo"]["returned"]["items"][0]["reminded"]
        self.assertEqual([r["manager"] for r in reminded], [self.manager.pk, self.manager2.pk])
        self.assertEqual([r["read"] for r in reminded], [False, False])

    # -------------------------------------------------------------- hours
    def test_hours_counts_published_shifts_only(self):
        self.publish_week(self.week, [self.shift(self.alex, self.day1, "08:00", "20:00", "full"),
                                      self.shift(self.alex, self.day2, "09:00", "13:00", "custom"),
                                      self.shift(self.sam, self.day1, "10:00", "22:00", "full")])
        # A draft in a second week must never count as scheduled hours.
        self.post("/api/schedule", {"week": self.week2, "version": 0,
                                    "rows": [self.shift(self.alex, "2030-03-11", "08:00", "16:00")]},
                  self.manager)
        hours = self.summary(self.week, self.week2)["hours"]
        self.assertEqual(hours["basis"], "published")
        by_id = {person["id"]: person for person in hours["employees"]}
        self.assertEqual(by_id[self.alex.pk]["minutes"], 960)
        self.assertEqual(by_id[self.sam.pk]["minutes"], 720)
        self.assertEqual(sorted(by_id), [self.alex.pk, self.sam.pk])
        self.assertEqual(len(by_id[self.alex.pk]["shifts"]), 2)
        self.assertEqual(by_id[self.alex.pk]["shifts"][0],
                         {"date": self.day1, "start": "08:00", "end": "20:00", "kind": "full", "minutes": 720})
        self.assertEqual(hours["total_minutes"], 1680)
        week_only = self.summary(self.week, self.week_end)["hours"]
        self.assertEqual(week_only["total_minutes"], hours["total_minutes"])
        self.assertEqual(week_only["employees"], hours["employees"])

    def test_hours_lists_zero_and_inactive_employees(self):
        pat = Account.objects.create_user("ov-pat", role="Employee", first_name="Pat", last_name="Ora")
        self.publish_week(self.week, [self.shift(self.alex, self.day1, "08:00", "12:00"),
                                      self.shift(pat, self.day1, "12:00", "18:00")])
        Account.objects.filter(pk=pat.pk).update(is_active=False)
        people = {person["id"]: person for person in self.summary(self.week, self.week)["hours"]["employees"]}
        self.assertEqual(people[self.alex.pk]["minutes"], 240)
        self.assertTrue(people[self.alex.pk]["active"])
        self.assertEqual(people[pat.pk]["minutes"], 360)
        self.assertFalse(people[pat.pk]["active"])
        self.assertEqual(people[self.sam.pk]["minutes"], 0)
        self.assertEqual(people[self.sam.pk]["shifts"], [])

    # -------------------------------------------------------------- audit
    def test_audit_filters_pagination_and_honest_details(self):
        self.publish_week(self.week, [self.shift(self.alex, self.day1, "08:00", "12:00")])
        bulk = Audit.objects.bulk_create([
            Audit(actor=self.alex, role="Employee", action="availability_save",
                  object=f"availability:{self.alex.pk}:{self.week}", result="saved", details={"index": index})
            for index in range(60)])
        self.restamp(Audit.objects.filter(pk__in=[row.pk for row in bulk]))
        self.restamp(Audit.objects.filter(action="publish"))
        Audit.objects.create(actor=self.manager, role="Manager", action="sidework_review",
                             object="assignment:99", result="approved", details={})
        self.restamp(Audit.objects.filter(action="sidework_review"))
        day = self.day1
        # The real publish event is listed alongside the direct fixtures.
        data = self.get(f"/api/overview/audit?from={day}&to={day}&action=publish&actor={self.manager.pk}").json()
        self.assertEqual(data["total"], 1)
        entry = data["entries"][0]
        self.assertEqual((entry["action"], entry["result"], entry["actor"]), ("publish", "published", "Jamie Park"))
        self.assertEqual(entry["details"]["count"], 1)
        # Paging over the bulk action.
        data = self.get(f"/api/overview/audit?from={day}&to={day}&action=availability_save&page=1").json()
        self.assertEqual((data["page"], data["page_size"], data["pages"]), (1, 50, 2))
        self.assertEqual(len(data["entries"]), 50)
        self.assertEqual(data["entries"][0]["at"] >= data["entries"][1]["at"], True)
        data = self.get(f"/api/overview/audit?from={day}&to={day}&action=availability_save&page=2").json()
        self.assertEqual(len(data["entries"]), 10)
        data = self.get(f"/api/overview/audit?from={day}&to={day}&action=availability_save&page=3").json()
        self.assertEqual(data["entries"], [])
        # Filtering by actor; empty results; details are shown exactly as recorded.
        data = self.get(f"/api/overview/audit?from={day}&to={day}&actor={self.manager.pk}&action=sidework_review").json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["entries"][0]["details"], {})
        self.assertIn("sidework_review", [a["value"] for a in data["filters"]["actions"]])
        self.assertIn("publish", [a["value"] for a in data["filters"]["actions"]])
        self.assertEqual(self.get(f"/api/overview/audit?from=2050-01-01&to=2050-01-02").json()["total"], 0)
        for query in (f"from={day}&to={day}&actor=999999", f"from={day}&to={day}&action=BAD!",
                      f"from={day}&to={day}&page=abc", f"from={day}&to={day}&page=0", "from=2030-03-04"):
            self.assertEqual(self.get("/api/overview/audit?" + query).status_code, 400, query)
        # Defaults to the current week when no range is given.
        self.assertEqual(self.get("/api/overview/audit").status_code, 200)

    # -------------------------------------------------------------- reminders
    def test_remind_send_dedup_and_item_validation(self):
        fixture = self.pending_fixture()
        before_counts = (Assignment.objects.count(), Submission.objects.count(), Review.objects.count())
        first = self.remind(self.manager, "assignment", fixture["opening_a"].pk)
        self.assertEqual(first.json()["result"], "sent")
        self.assertEqual(Reminder.objects.count(), 1)
        repeat = self.remind(self.manager, "assignment", fixture["opening_a"].pk)
        self.assertEqual(repeat.json()["result"], "already_exists")
        self.assertEqual(Reminder.objects.count(), 1)
        other = self.remind(self.manager2, "assignment", fixture["opening_a"].pk)
        self.assertEqual(other.json()["result"], "sent")
        self.assertEqual(Reminder.objects.count(), 2)
        self.assertEqual([r.recipient_id for r in Reminder.objects.order_by("id")],
                         [self.manager.pk, self.manager2.pk])
        label = Reminder.objects.get(recipient=self.manager).item_label
        self.assertIn("A", label)
        self.assertIn("opening", label)
        self.assertIn("Alex Rivera", label)
        rows = Audit.objects.filter(action="reminder_send").order_by("id")
        self.assertEqual([row.details["recipient"] for row in rows],
                         [self.manager.pk, self.manager.pk, self.manager2.pk])
        self.assertEqual([row.result for row in rows], ["sent", "duplicate", "sent"])
        for row in rows:
            self.assertEqual(row.actor_id, self.owner.pk)
            self.assertEqual(row.role, "Owner")
        # Reminding never touches business records.
        self.assertEqual((Assignment.objects.count(), Submission.objects.count(), Review.objects.count()),
                         before_counts)
        # Validation.
        response = self.remind(self.alex, "assignment", fixture["opening_a"].pk)
        self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_manager"))
        for payload in ({"manager_id": self.manager.pk, "item_type": "assignment", "item_id": 999999},
                        {"manager_id": self.manager.pk, "item_type": "day", "item_id": self.day1},
                        {"manager_id": self.manager.pk, "item_type": "week", "item_id": self.week},
                        {"manager_id": self.manager.pk, "item_type": "assignment", "item_id": "x"}):
            response = self.post("/api/overview/remind", payload)
            self.assertEqual(response.status_code, 400, payload)
        self.assertEqual(Reminder.objects.count(), 2)
        inactive = Account.objects.create_user("ov-mgr-off", role="Manager")
        Account.objects.filter(pk=inactive.pk).update(is_active=False)
        self.assertEqual(self.remind(inactive, "assignment", fixture["opening_a"].pk).status_code, 400)

    def test_remind_day_item_uses_failed_run(self):
        section = self.section("A")
        self.task(section, "opening")
        self.enable(self.day1, [section])
        with patch("schedule.sidework.build_plan", side_effect=RuntimeError("boom")):
            self.publish_week(self.week, [self.shift(self.alex, self.day1)])
        self.assertEqual(AssignmentRun.objects.get(date=self.day1).status, "failed")
        response = self.remind(self.manager, "day", self.day1)
        self.assertEqual(response.json()["result"], "sent")
        reminder = Reminder.objects.get(recipient=self.manager)
        self.assertEqual(reminder.item_key, f"day:{self.day1}")
        self.assertIn("assignment failed", reminder.item_label)

    def test_reminder_visibility_read_and_isolation(self):
        fixture = self.pending_fixture()
        self.remind(self.manager, "assignment", fixture["opening_a"].pk)
        reminder = Reminder.objects.get(recipient=self.manager)
        # Only the chosen manager can see it.
        data = self.get("/api/reminders", self.manager).json()
        self.assertEqual(data["unread"], 1)
        item = data["items"][0]
        self.assertEqual(item["id"], reminder.pk)
        self.assertEqual(item["sender"], "Morgan Chen")
        self.assertEqual(item["link"], f"/reviews/?assignment={fixture['opening_a'].pk}")
        self.assertIsNone(item["read_at"])
        self.assertEqual(self.get("/api/reminders", self.manager2).json()["items"], [])
        self.assertEqual(self.post("/api/reminders/read", {"id": reminder.pk}, self.manager2).status_code, 404)
        self.assertEqual(self.post("/api/reminders/read", {"id": 999999}, self.manager).status_code, 404)
        self.assertEqual(self.post("/api/reminders/read", {"id": reminder.pk}, self.alex).status_code, 403)
        # Mark read records the reader and stays idempotent.
        first = self.post("/api/reminders/read", {"id": reminder.pk}, self.manager)
        self.assertEqual(first.json()["result"], "read")
        reminder.refresh_from_db()
        self.assertEqual(reminder.read_by_id, self.manager.pk)
        self.assertEqual(self.get("/api/reminders", self.manager).json()["unread"], 0)
        again = self.post("/api/reminders/read", {"id": reminder.pk}, self.manager)
        self.assertEqual(again.json()["result"], "already_read")
        self.assertEqual(Audit.objects.filter(action="reminder_read").count(), 1)
        read_audit = Audit.objects.get(action="reminder_read")
        self.assertEqual(read_audit.actor_id, self.manager.pk)
        self.assertEqual(read_audit.details["item"], reminder.item_key)
        # Reading does not resolve the underlying item.
        latest = sidework.latest_submission(fixture["opening_a"])
        self.assertEqual(Review.objects.get(submission=latest).decision, "returned")
        for payload in ({}, {"id": "x"}, {"id": None}):
            self.assertEqual(self.post("/api/reminders/read", payload, self.manager).status_code, 400, payload)

    def test_inactive_actors_still_listed_and_filtered(self):
        self.pending_fixture()
        Account.objects.filter(pk=self.alex.pk).update(is_active=False)
        # No explicit range: the default current week covers records just written.
        data = self.get("/api/overview/audit").json()
        actors = {actor["id"]: actor for actor in data["filters"]["actors"]}
        self.assertFalse(actors[self.alex.pk]["active"])
        filtered = self.get(f"/api/overview/audit?actor={self.alex.pk}").json()
        self.assertGreaterEqual(filtered["total"], 1)
        self.assertTrue(all(entry["actor_id"] == self.alex.pk for entry in filtered["entries"]))

    # -------------------------------------------------------------- operations summary
    def test_operations_counts_links_boundaries_and_draft_exclusion(self):
        self.pending_fixture()
        # Real events carry current timestamps; bring them into the fixed range.
        self.restamp(Audit.objects.all())
        ops = self.summary(self.day1, self.day1)["operations"]
        self.assertEqual((ops["from"], ops["to"], ops["range_days"], ops["source"]),
                         (self.day1, self.day1, 1, "system"))
        todo_entries = {entry["key"]: entry for entry in ops["entries"] if entry["type"] == "todo"}
        self.assertEqual([todo_entries[key]["count"] for key in
                         ("unassigned", "failed", "submitted", "returned")], [1, 0, 1, 1])
        for key, entry in todo_entries.items():
            self.assertEqual(entry["link"], f"#todo-{key}")
        hours_entry = next(entry for entry in ops["entries"] if entry["type"] == "hours")
        # One published shift for Alex on day 1: 08:00-11:00 = 180 minutes.
        self.assertEqual((hours_entry["total_minutes"], hours_entry["employees"],
                          hours_entry["shifts"], hours_entry["link"]), (180, 1, 1, "#hours"))
        audit_entry = next(entry for entry in ops["entries"] if entry["type"] == "audit")
        self.assertEqual(audit_entry["total"], Audit.objects.count())
        self.assertGreaterEqual(audit_entry["counts"]["publish"], 1)
        self.assertEqual(audit_entry["counts"]["sidework_submit"], 2)
        self.assertEqual(audit_entry["counts"]["sidework_review"], 1)
        self.assertEqual(audit_entry["counts"]["reminder_send"], 0)
        self.assertEqual(audit_entry["link"], "#audit-list")
        self.assertFalse(ops["empty"])
        # Boundary dates are inclusive: the day before still counts day-1 items.
        self.assertEqual(self.summary("2030-03-03", self.day1)["operations"]["entries"][0]["count"], 1)
        # An empty range shows an explicit empty state with honest zero counts.
        empty = self.summary(self.empty_week, self.empty_week)["operations"]
        self.assertTrue(empty["empty"])
        self.assertEqual([entry["count"] for entry in empty["entries"] if entry["type"] == "todo"],
                         [0, 0, 0, 0])
        self.assertEqual(next(e for e in empty["entries"] if e["type"] == "hours")["total_minutes"], 0)
        self.assertEqual(next(e for e in empty["entries"] if e["type"] == "audit")["total"], 0)
        # A draft-only week stays excluded from scheduled hours.
        self.post("/api/schedule", {"week": self.week2, "version": 0,
                                    "rows": [self.shift(self.alex, "2030-03-11", "08:00", "16:00")]},
                  self.manager)
        wide = self.summary(self.day1, "2030-03-11")["operations"]
        self.assertEqual(next(e for e in wide["entries"] if e["type"] == "hours")["total_minutes"], 180)

    def test_operations_totals_exceed_display_caps(self):
        # 60 audit rows: the listing pages at 50 but the summary total is the full count.
        bulk = Audit.objects.bulk_create([
            Audit(actor=self.alex, role="Employee", action="availability_save",
                  object="availability:bulk", result="saved", details={}) for _ in range(60)])
        self.restamp(Audit.objects.filter(pk__in=[row.pk for row in bulk]))
        data = self.summary(self.day1, self.day1)
        audit_entry = next(e for e in data["operations"]["entries"] if e["type"] == "audit")
        self.assertEqual(audit_entry["total"], 60)
        listing = self.get(f"/api/overview/audit?from={self.day1}&to={self.day1}&page=1").json()
        self.assertEqual((listing["total"], len(listing["entries"])), (60, 50))
        # 108 unassigned assignments: items cap at 100 but the total stays full-scope.
        days = ["2030-03-04", "2030-03-05", "2030-03-06", "2030-03-07", "2030-03-08",
                "2030-03-09", "2030-03-10", "2030-03-11", "2030-03-12"]
        templates = []
        for name in ("S1", "S2", "S3", "S4"):
            section_id = self.section(name)
            for slot in ("opening", "midshift", "closing"):
                self.task(section_id, slot)
        templates = list(TaskTemplate.objects.all())
        Assignment.objects.bulk_create([
            Assignment(date=day, template=template, section=template.section,
                       section_name=template.section.name, slot=template.slot,
                       title=template.title, standard="", evidence_requirement="",
                       reference_photo_ids=[], employee=None, origin="auto")
            for day in days for template in templates])
        data = self.summary("2030-03-04", "2030-03-12")
        self.assertEqual(data["todo"]["unassigned"]["total"], 108)
        self.assertLessEqual(len(data["todo"]["unassigned"]["items"]), 100)
        entry = next(e for e in data["operations"]["entries"]
                     if e["type"] == "todo" and e["key"] == "unassigned")
        self.assertEqual(entry["count"], 108)

    def test_operations_summary_owner_only(self):
        self.pending_fixture()
        for actor in (self.manager, self.alex):
            response = self.get(f"/api/overview/summary?from={self.day1}&to={self.day1}", actor)
            self.assertEqual(response.status_code, 403)
        self.assertIn("operations", self.summary(self.day1, self.day1))
        mine = self.get("/api/sidework/mine", self.alex).json()
        self.assertNotIn("operations", str(mine))
        # Anonymous access is last because it leaves the client logged out.
        self.assertEqual(self.get(f"/api/overview/summary?from={self.day1}&to={self.day1}",
                                 anonymous=True).status_code, 401)
