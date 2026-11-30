"""Owner activity log: plain-English summaries, people totals and filters."""
from datetime import timedelta

from django.test import Client, TestCase
from django.utils import timezone

from .models import Account, Audit


class ActivityLogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create_user("owner.log", password="x", role="Owner", first_name="Morgan", last_name="Chen")
        cls.manager = Account.objects.create_user("manager.log", password="x", role="Manager", first_name="Jamie", last_name="Park")
        cls.alex = Account.objects.create_user("alex.log", password="x", role="Employee", first_name="Alex", last_name="Rivera")
        Audit.objects.create(actor=cls.manager, role="Manager", action="publish", object="2026-11-30", result="published")
        Audit.objects.create(actor=cls.manager, role="Manager", action="publish", object="2026-11-23", result="stale_version")
        Audit.objects.create(actor=cls.owner, role="Owner", action="account_deactivate",
                             object=f"account:{cls.alex.pk}", result="deactivated", details={"username": "alex.log"})
        Audit.objects.create(actor=cls.owner, role="Owner", action="sidework_review", object="assignment:3",
                             result="returned", details={"reason": "Missing photo"})
        Audit.objects.create(actor=cls.alex, role="Employee", action="availability_save",
                             object=f"availability:{cls.alex.pk}:2026-11-30", result="saved")
        Audit.objects.create(actor=None, role="System", action="prescreen", object="submission:1", result="approved")

    def fetch(self, viewer, **params):
        client = Client()
        client.force_login(viewer)
        today = timezone.localdate()
        query = {"from": str(today - timedelta(days=1)), "to": str(today + timedelta(days=1)), **params}
        return client.get("/api/overview/audit", query)

    def test_entries_read_as_plain_english(self):
        entries = {e["summary"] for e in self.fetch(self.owner).json()["entries"]}
        self.assertIn("published the schedule for the week of Nov 30, 2026", entries)
        self.assertIn("could not publish the week of Nov 23, 2026: stale version", entries)
        self.assertIn("deactivated Alex Rivera", entries)
        self.assertIn("returned a sidework task — Missing photo", entries)
        self.assertIn("saved availability for the week of Nov 30, 2026 (week locked)", entries)

    def test_people_totals_list_each_person_once_and_skip_system(self):
        people = {p["name"]: p["count"] for p in self.fetch(self.owner).json()["people"]}
        self.assertEqual(people, {"Morgan Chen": 2, "Jamie Park": 2, "Alex Rivera": 1})

    def test_filters_by_person_and_action(self):
        data = self.fetch(self.owner, action="publish").json()
        self.assertEqual(data["total"], 2)
        data = self.fetch(self.owner, actor=self.owner.pk).json()
        self.assertEqual({e["actor"] for e in data["entries"]}, {"Morgan Chen"})

    def test_action_options_have_readable_labels(self):
        options = {a["value"]: a["label"] for a in self.fetch(self.owner).json()["filters"]["actions"]}
        self.assertEqual(options["publish"], "Published schedule")
        self.assertEqual(options["account_deactivate"], "Deactivated account")

    def test_only_owner_reads_the_log(self):
        self.assertEqual(self.fetch(self.manager).status_code, 403)

    def test_unknown_or_hand_actions_still_read_clearly(self):
        from types import SimpleNamespace
        from .activity import describe
        row = SimpleNamespace(action="reassign", result="assigned", object="assignment:4", details={})
        self.assertEqual(describe(row, {}), "reassigned a sidework task")
        row = SimpleNamespace(action="future_action", result="done", object="x:1", details={})
        self.assertEqual(describe(row, {}), "future action (done)")
