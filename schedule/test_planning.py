"""Shift-type times, shift templates and week templates (specs/07)."""
from datetime import date

from django.test import TestCase, override_settings

from .models import (Account, Audit, Availability, Schedule, ShiftTemplate,
                     ShiftTypeTime, WeekTemplate)
from . import planning


@override_settings(TIME_ZONE="America/New_York", WEEK_START=0)
class PlanningTests(TestCase):
    week = "2030-08-05"       # a Monday
    target = "2030-08-12"     # the following Monday

    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create_user("pl-owner", role="Owner")
        cls.manager = Account.objects.create_user("pl-manager", role="Manager")
        cls.alex = Account.objects.create_user("pl-alex", role="Employee", first_name="Alex", last_name="Rivera")
        cls.sam = Account.objects.create_user("pl-sam", role="Employee", first_name="Sam", last_name="Lin")

    def setUp(self):
        self.client.force_login(self.manager)

    # ---------------------------------------------------------------- shift-type times
    def test_type_times_upsert_demo_flag_and_permissions(self):
        ShiftTypeTime.objects.create(kind="late", start="15:00", end="23:00", is_demo=True)
        # Every active role reads the same source.
        self.client.force_login(self.alex)
        data = self.client.get("/api/shift-types").json()
        self.assertEqual([t["kind"] for t in data["types"]], ["early", "late", "full"])
        late = next(t for t in data["types"] if t["kind"] == "late")
        self.assertEqual((late["start"], late["end"], late["is_demo"]), ("15:00", "23:00", True))
        self.assertTrue(all(t["start"] is None for t in data["types"] if t["kind"] != "late"))
        # Employees cannot write; managers and the owner can.
        response = self.client.post("/api/shift-types", {"kind": "early", "start": "07:00", "end": "15:00"},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 403)
        self.client.force_login(self.manager)
        response = self.client.post("/api/shift-types", {"kind": "early", "start": "07:00", "end": "15:00"},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        # Editing a demo row makes it a real configuration.
        record = ShiftTypeTime.objects.get(kind="early")
        self.assertFalse(record.is_demo)
        # Upsert and owner writes work too.
        self.client.force_login(self.owner)
        self.client.post("/api/shift-types", {"kind": "late", "start": "15:30", "end": "23:00"},
                         content_type="application/json")
        self.assertEqual(ShiftTypeTime.objects.get(kind="late").start.strftime("%H:%M"), "15:30")
        for payload in ({"kind": "night", "start": "15:00", "end": "23:00"},
                        {"kind": "early", "start": "15:00", "end": "07:00"},
                        {"kind": "early", "start": "bad", "end": "15:00"}):
            self.assertEqual(self.client.post("/api/shift-types", payload,
                                              content_type="application/json").status_code, 400, payload)
        self.assertTrue(Audit.objects.filter(action="shift_type_save", result="saved").exists())

    # ---------------------------------------------------------------- shift templates
    def test_shift_templates_crud(self):
        response = self.client.post("/api/shift-templates", {"action": "create", "name": "Brunch",
                                                             "start": "09:00", "end": "14:00"},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        template_id = response.json()["id"]
        self.assertEqual(self.client.post("/api/shift-templates", {"action": "create", "name": "Brunch",
                                                                   "start": "10:00", "end": "15:00"},
                                          content_type="application/json").status_code, 409)
        self.client.post("/api/shift-templates", {"action": "deactivate", "id": template_id},
                         content_type="application/json")
        self.assertFalse(ShiftTemplate.objects.get(pk=template_id).active)
        self.client.force_login(self.alex)
        self.assertEqual(self.client.get("/api/shift-templates").status_code, 403)
        self.assertTrue(Audit.objects.filter(action="shift_template_save").exists())

    # ---------------------------------------------------------------- week templates
    def publish_source(self):
        rows = [{"employee": self.alex.pk, "date": self.week, "start": "08:00", "end": "16:00", "kind": "full"},
                {"employee": self.sam.pk, "date": self.week, "start": "16:00", "end": "23:00", "kind": "late"}]
        self.client.post("/api/schedule", {"week": self.week, "version": 0, "rows": rows},
                         content_type="application/json")
        result = self.client.post("/api/publish", {"week": self.week, "version": 1, "confirmed": True},
                                  content_type="application/json")
        self.assertEqual(result.json()["result"], "published", result.content)

    def save_source_draft(self):
        rows = [{"employee": self.alex.pk, "date": self.week, "start": "08:00", "end": "16:00", "kind": "full"},
                {"employee": self.sam.pk, "date": "2030-08-06", "start": "16:00", "end": "23:00", "kind": "late"}]
        response = self.client.post("/api/schedule", {"week": self.week, "version": 0, "rows": rows},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)

    def template_id(self, name="Standard week"):
        response = self.client.post("/api/week-templates", {"name": name, "week": self.week},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["id"]

    def test_week_template_save_and_snapshot(self):
        self.save_source_draft()
        template_id = self.template_id()
        rows = WeekTemplate.objects.get(pk=template_id).rows
        self.assertEqual({row["day_offset"] for row in rows}, {0, 1})
        self.assertTrue(Audit.objects.filter(action="week_template_save", result="created").exists())
        # An empty source week cannot become a template.
        self.assertEqual(self.client.post("/api/week-templates", {"name": "Empty", "week": "2030-09-02"},
                                          content_type="application/json").status_code, 409)
        # Employee access is refused.
        self.client.force_login(self.alex)
        self.assertEqual(self.client.get("/api/week-templates").status_code, 403)

    def test_preview_categorizes_and_cancel_changes_nothing(self):
        self.save_source_draft()
        template_id = self.template_id()
        # Target draft has one overlapping cell and an availability mismatch.
        self.client.post("/api/schedule", {"week": self.target, "version": 0,
                                           "rows": [{"employee": self.alex.pk, "date": self.target,
                                                     "start": "09:00", "end": "17:00", "kind": "full"}]},
                         content_type="application/json")
        Availability.objects.create(employee=self.sam, week=self.target, version=1,
                                    rows=[{"date": self.target, "start": "10:00", "end": "18:00"}])
        Account.objects.filter(pk=self.sam.pk).update(is_active=False)
        preview = self.client.post("/api/week-templates", {"action": "preview", "id": template_id,
                                                           "week": self.target},
                                   content_type="application/json").json()
        self.assertEqual(preview["version"], 1)
        # Alex's template Monday is occupied in the target; Sam is deactivated.
        self.assertEqual(preview["additions"], [])
        self.assertEqual([(r["employee"], r["date"]) for r in preview["occupied"]],
                         [(self.alex.pk, self.target)])
        self.assertEqual([r["employee"] for r in preview["unavailable"]], [self.sam.pk])
        # Preview writes nothing.
        self.assertEqual(Schedule.objects.get(week=self.target).version, 1)
        Account.objects.filter(pk=self.sam.pk).update(is_active=True)

    def test_apply_merges_keeps_occupied_and_is_idempotent(self):
        self.save_source_draft()
        template_id = self.template_id()
        self.client.post("/api/schedule", {"week": self.target, "version": 0,
                                           "rows": [{"employee": self.alex.pk, "date": self.target,
                                                     "start": "09:00", "end": "17:00", "kind": "full"}]},
                         content_type="application/json")
        result = self.client.post("/api/week-templates", {"action": "apply", "id": template_id,
                                                          "week": self.target, "version": 1},
                                  content_type="application/json").json()
        self.assertEqual(result["result"], "applied")
        self.assertEqual(result["applied"], 1)
        schedule = Schedule.objects.get(week=self.target)
        self.assertEqual(schedule.version, 2)
        self.assertEqual(len(schedule.rows), 2)
        self.assertEqual(schedule.status, "draft")
        # Existing rows are never overwritten.
        kept = next(row for row in schedule.rows if row["employee"] == self.alex.pk)
        self.assertEqual((kept["start"], kept["end"]), ("09:00", "17:00"))
        # Repeating the apply adds nothing and does not bump the version.
        again = self.client.post("/api/week-templates", {"action": "apply", "id": template_id,
                                                         "week": self.target, "version": 2},
                                 content_type="application/json").json()
        self.assertEqual((again["result"], again["applied"]), ("no_additions", 0))
        self.assertEqual(Schedule.objects.get(week=self.target).version, 2)
        self.assertTrue(Audit.objects.filter(action="week_template_apply", result="applied",
                                             details__applied=1).exists())

    def test_apply_version_conflict_and_published_target(self):
        self.save_source_draft()
        template_id = self.template_id()
        # A target draft exists at version 1; applying with a stale version is refused.
        self.client.post("/api/schedule", {"week": self.target, "version": 0, "rows": []},
                         content_type="application/json")
        conflict = self.client.post("/api/week-templates", {"action": "apply", "id": template_id,
                                                            "week": self.target, "version": 0},
                                    content_type="application/json")
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(Schedule.objects.get(week=self.target).version, 1)
        # Applying to a published week is refused outright.
        self.publish_source()
        other = self.template_id(name="Published source")
        published = self.client.post("/api/week-templates", {"action": "apply", "id": other,
                                                             "week": self.week, "version": 1},
                                    content_type="application/json")
        self.assertEqual(published.status_code, 409)

    def test_apply_respects_availability_but_never_blocks(self):
        self.save_source_draft()
        template_id = self.template_id()
        # Sam provided 10:00-18:00 on the target Tuesday; the template shift falls outside.
        Availability.objects.create(employee=self.sam, week=self.target, version=1,
                                    rows=[{"date": "2030-08-13", "start": "10:00", "end": "18:00"}])
        preview = self.client.post("/api/week-templates", {"action": "preview", "id": template_id,
                                                           "week": self.target},
                                   content_type="application/json").json()
        mismatched = [r for r in preview["mismatched"] if r["employee"] == self.sam.pk]
        self.assertEqual(mismatched[0]["reason"], "outside_availability")
        result = self.client.post("/api/week-templates", {"action": "apply", "id": template_id,
                                                          "week": self.target, "version": 0},
                                  content_type="application/json").json()
        # Advisory only: the shift is still added; business rules stay unchanged.
        self.assertEqual(result["applied"], 2)
