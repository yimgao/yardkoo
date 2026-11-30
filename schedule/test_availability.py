from datetime import date, datetime, timezone
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone as clock

from . import availability, services
from .models import Account, Audit, Availability, Schedule, Shift


@override_settings(TIME_ZONE="America/New_York", WEEK_START=0)
class AvailabilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.employee = Account.objects.create_user(username="availability-alex", role="Employee")
        cls.other = Account.objects.create_user(username="availability-sam", role="Employee")
        cls.manager = Account.objects.create_user(username="availability-manager", role="Manager")
        cls.owner = Account.objects.create_user(username="availability-owner", role="Owner")

    def setUp(self):
        self.client.force_login(self.employee)
        self.now = patch("schedule.availability.clock.now", return_value=datetime(2026, 11, 18, 15, tzinfo=timezone.utc))
        self.now.start()
        self.addCleanup(self.now.stop)
        self.week = "2026-11-23"
        self.row = {"date": self.week, "start": "09:00", "end": "17:00"}
        self.payload = {"week": self.week, "version": 0, "rows": [self.row]}

    def unlock(self, employee=None):
        """Simulate a manager reset for tests focused on save semantics (no version bump)."""
        Availability.objects.filter(employee=employee or self.employee).update(locked=False)

    def post(self, payload=None, url="/api/availability"):
        return self.client.post(url, self.payload if payload is None else payload, content_type="application/json")

    def test_missing_record_default_week(self):
        self.assertEqual(self.client.get("/api/availability").json(), {
            "week": self.week, "employee": self.employee.pk, "version": 0, "locked": False,
            "rows": [], "next_week": self.week})
        self.assertFalse(Availability.objects.exists())

    def test_create_read_update_clear_and_audit(self):
        first = self.post()
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), self.client.get("/api/availability").json())
        self.assertEqual(first.json()["version"], 1)
        updated = {**self.row, "start": "10:00"}
        self.unlock()
        self.assertEqual(self.post({**self.payload, "version": 1, "rows": [updated]}).json()["version"], 2)
        self.unlock()
        self.assertEqual(self.post({**self.payload, "version": 2, "rows": []}).json()["rows"], [])
        record = Availability.objects.get()
        self.assertEqual(record.version, 3)
        self.assertIsNotNone(record.updated_at)
        logs = list(Audit.objects.order_by("id"))
        self.assertEqual(len(logs), 3)
        for i, (log, before, after) in enumerate(zip(logs, [[], [self.row], [updated]], [[self.row], [updated], []]), 1):
            self.assertEqual((log.actor_id, log.role, log.action, log.object, log.result),
                             (self.employee.pk, "Employee", "availability_save", f"availability:{self.employee.pk}:{self.week}", "saved"))
            self.assertEqual(log.details, {"version": i, "before": before, "after": after, "locked": True})

    def test_first_empty_save_has_version(self):
        self.assertEqual(self.post({**self.payload, "rows": []}).json()["version"], 1)
        self.assertEqual(Audit.objects.get().details["after"], [])

    def test_full_replacement_and_sort(self):
        later = {**self.row, "date": "2026-11-25"}
        self.assertEqual(self.post({**self.payload, "rows": [later, self.row]}).json()["rows"], [self.row, later])
        self.unlock()
        self.assertEqual(self.post({**self.payload, "version": 1, "rows": [later]}).json()["rows"], [later])

    def test_anonymous(self):
        self.client.logout()
        self.assertEqual(self.client.get("/api/availability").status_code, 401)
        self.assertEqual(self.post().status_code, 401)

    def test_deactivated_existing_session(self):
        Account.objects.filter(pk=self.employee.pk).update(is_active=False)
        self.assertEqual(self.client.get("/api/availability").status_code, 401)
        self.assertEqual(self.post().status_code, 401)

    def test_unknown_role(self):
        Account.objects.filter(pk=self.employee.pk).update(role="Other")
        self.assertEqual(self.client.get("/api/availability").status_code, 403)
        self.assertEqual(self.post().status_code, 403)

    def test_employee_query_spoof(self):
        for value in [self.other.pk, self.manager.pk, "", "bad", "0"]:
            with self.subTest(value=value):
                url = f"/api/availability?employee={value}"
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.post(url=url).status_code, 403)
        self.assertEqual(self.client.get(f"/api/availability?employee={self.other.pk}&employee={self.employee.pk}").status_code, 403)
        self.assertFalse(Availability.objects.exists())

    def test_employee_payload_spoof(self):
        for value in [self.other.pk, str(self.other.pk), None, True, [], {}, ""]:
            with self.subTest(value=value):
                self.assertEqual(self.post({**self.payload, "employee": value}).status_code, 403)
        self.assertFalse(Availability.objects.exists())

    def test_explicit_self(self):
        self.assertEqual(self.post({**self.payload, "employee": self.employee.pk}, f"/api/availability?employee={self.employee.pk}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/availability?employee={self.employee.pk}").json()["rows"], [self.row])

    def test_managers_read_only(self):
        self.post()
        for actor in [self.manager, self.owner]:
            self.client.force_login(actor)
            self.assertEqual(self.client.get(f"/api/availability?employee={self.employee.pk}").json()["rows"], [self.row])
            self.assertEqual(self.client.get(f"/api/availability?employee={self.other.pk}").json()["version"], 0)
            self.assertEqual(self.post().status_code, 403)
            self.assertEqual(self.post({**self.payload, "employee": self.employee.pk}).status_code, 403)
        self.assertEqual(Audit.objects.count(), 1)

    def test_manager_invalid_employee(self):
        self.client.force_login(self.manager)
        for value in [None, "", "abc", "-1", "1.0", "9" * 100, str(self.manager.pk), "999999"]:
            url = "/api/availability" + (f"?employee={value}" if value is not None else "")
            with self.subTest(value=value):
                self.assertEqual(self.client.get(url).status_code, 400)

    def test_manager_can_read_inactive_employee_history(self):
        self.post()
        Account.objects.filter(pk=self.employee.pk).update(is_active=False)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(f"/api/availability?employee={self.employee.pk}").json()["version"], 1)

    def test_two_employees_independent_versions(self):
        self.post()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/api/availability").json()["version"], 0)
        self.assertEqual(self.post({**self.payload, "rows": []}).json()["version"], 1)
        self.assertEqual(Availability.objects.get(employee=self.employee).rows, [self.row])
        self.assertEqual(Availability.objects.count(), 2)

    def test_stale_create_update_clear_and_retry(self):
        self.assertEqual(self.post({**self.payload, "version": 1}).status_code, 409)
        self.post()
        self.unlock()
        for rows in [[], [self.row]]:
            response = self.post({**self.payload, "rows": rows})
            self.assertEqual((response.status_code, response.json()["error"]), (409, "stale_version"))
        self.assertEqual(Availability.objects.get().rows, [self.row])
        self.assertEqual(Audit.objects.count(), 1)
        self.unlock()
        self.assertEqual(self.post({**self.payload, "version": 1, "rows": []}).status_code, 200)
        self.assertEqual(self.post({**self.payload, "version": 1}).status_code, 409)

    def test_invalid_versions(self):
        for value in [None, True, False, -1, 0.0, "0", [], {}]:
            with self.subTest(value=value):
                response = self.post({**self.payload, "version": value})
                self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_version"))

    def test_required_fields(self):
        for field in self.payload:
            with self.subTest(field=field):
                self.assertEqual(self.post({key: value for key, value in self.payload.items() if key != field}).status_code, 400)
        self.assertFalse(Availability.objects.exists())

    def test_invalid_json(self):
        for body in ['null', '[]', 'true', '"text"', '{', b'\xff']:
            with self.subTest(body=body):
                self.assertEqual(self.client.post("/api/availability", body, content_type="application/json").status_code, 400)

    def test_methods(self):
        for method in ["put", "patch", "delete", "head", "options"]:
            self.assertEqual(getattr(self.client, method)("/api/availability").status_code, 405)

    def test_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.employee)
        self.assertEqual(client.post("/api/availability", self.payload, content_type="application/json").status_code, 403)
        client.get("/profile/")
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.post("/api/availability", self.payload, content_type="application/json", HTTP_X_CSRFTOKEN=token).status_code, 200)

    def test_invalid_week(self):
        for value in [None, "", "2026-11-24", "2026-02-30", "2026-1-1", "20261123", 20261123, [], "9999-99-99"]:
            with self.subTest(value=value):
                self.assertEqual(self.post({**self.payload, "week": value}).status_code, 400)
        for value in ["", "20261123", "2026-11-24", "9999-99-99"]:
            self.assertEqual(self.client.get("/api/availability", {"week": value}).status_code, 400)

    def test_only_next_week_writable_history_readable(self):
        for week in ["2026-11-16", "2026-11-30", "2025-01-06"]:
            self.assertEqual(self.post({**self.payload, "week": week, "rows": []}).json()["error"], "next_week_only")
            self.assertEqual(self.client.get("/api/availability", {"week": week}).status_code, 200)
        self.post()
        with patch("schedule.availability.clock.now", return_value=datetime(2026, 11, 23, 5, tzinfo=timezone.utc)):
            self.assertEqual(self.post({**self.payload, "version": 1}).status_code, 400)
            self.assertEqual(self.client.get("/api/availability", {"week": self.week}).json()["rows"], [self.row])
            self.assertEqual(self.client.get("/api/availability").json()["next_week"], "2026-11-30")

    def test_configured_timezone_not_activated_timezone(self):
        with patch("schedule.availability.clock.now", return_value=datetime(2026, 11, 23, 2, tzinfo=timezone.utc)), clock.override("Asia/Shanghai"):
            self.assertEqual(availability.next_week(), date(2026, 11, 23))
            with override_settings(TIME_ZONE="Asia/Shanghai"):
                self.assertEqual(availability.next_week(), date(2026, 11, 30))

    def test_configured_week_start(self):
        with override_settings(WEEK_START=6):
            self.assertEqual(availability.next_week(), date(2026, 11, 22))
            self.assertEqual(self.post({"week": "2026-11-22", "version": 0, "rows": []}).status_code, 200)
            self.assertEqual(self.post().status_code, 400)

    def test_invalid_row_shapes(self):
        for rows in [None, {}, "", [None], [[]], [{}], [self.row] * 8, [{**self.row, "employee": self.other.pk}], [{"date": self.week, "start": "09:00"}]]:
            with self.subTest(rows=rows):
                self.assertEqual(self.post({**self.payload, "rows": rows}).status_code, 400)
        self.assertFalse(Availability.objects.exists())

    def test_invalid_row_dates(self):
        for value in [None, [], 1, "2026-11-22", "2026-11-30", "2026-02-30", "20261123", "2026-11-23T00:00"]:
            with self.subTest(value=value):
                self.assertEqual(self.post({**self.payload, "rows": [{**self.row, "date": value}]}).json()["error"], "invalid_date")

    def test_invalid_times_and_overnight(self):
        for start, end in [(None, "17:00"), ([], "17:00"), (900, "17:00"), ("9:00", "17:00"), ("09:00:00", "17:00"), (" 09:00", "17:00"), ("09:00", "24:00"), ("09:60", "17:00"), ("17:00", "17:00"), ("22:00", "02:00"), ("09:00", "17:0"), ("09:00", None)]:
            with self.subTest(start=start, end=end):
                response = self.post({**self.payload, "rows": [{**self.row, "start": start, "end": end}]})
                self.assertEqual(response.json()["error"], "invalid_time")

    def test_day_boundaries_and_seven_days(self):
        rows = [{"date": f"2026-11-{day}", "start": "00:00", "end": "23:59"} for day in range(23, 30)]
        self.assertEqual(self.post({**self.payload, "rows": rows}).json()["rows"], rows)

    def test_duplicate_day(self):
        response = self.post({**self.payload, "rows": [self.row, {**self.row, "start": "18:00", "end": "19:00"}]})
        self.assertEqual(response.json()["error"], "multiple_segments_pending")

    def test_dst_gap_and_fold(self):
        for now, week, day, bad in [(datetime(2026, 3, 1, 15, tzinfo=timezone.utc), "2026-03-02", "2026-03-08", "02:30"), (datetime(2026, 10, 25, 15, tzinfo=timezone.utc), "2026-10-26", "2026-11-01", "01:30")]:
            with patch("schedule.availability.clock.now", return_value=now):
                for start, end in [(bad, "04:00"), ("00:00", bad)]:
                    with self.subTest(day=day, start=start, end=end):
                        response = self.post({"week": week, "version": 0, "rows": [{"date": day, "start": start, "end": end}]})
                        self.assertEqual(response.json()["error"], "ambiguous_time")
                self.assertEqual(self.post({"week": week, "version": 0, "rows": [{"date": day, "start": "03:00", "end": "04:00"}]}).status_code, 200)

    def test_invalid_update_preserves_data_and_retry(self):
        self.post()
        self.unlock()
        before = list(Availability.objects.values())
        self.assertEqual(self.post({**self.payload, "version": 1, "rows": [self.row, {}]}).status_code, 400)
        self.assertEqual(list(Availability.objects.values()), before)
        self.assertEqual(Audit.objects.count(), 1)
        self.unlock()
        self.assertEqual(self.post({**self.payload, "version": 1, "rows": []}).status_code, 200)

    def test_audit_failure_rolls_back_create_update_and_clear(self):
        with patch("schedule.availability.audit", side_effect=RuntimeError("audit failed")):
            with self.assertRaises(RuntimeError):
                self.post()
        self.assertFalse(Availability.objects.exists())
        self.post()
        for rows in [[], [{**self.row, "start": "10:00"}]]:
            self.unlock()
            before = list(Availability.objects.values())
            with patch("schedule.availability.audit", side_effect=RuntimeError("audit failed")):
                with self.assertRaises(RuntimeError):
                    self.post({**self.payload, "version": 1, "rows": rows})
            self.assertEqual(list(Availability.objects.values()), before)
        self.assertEqual(Audit.objects.count(), 1)

    def test_read_failure_is_not_an_empty_success(self):
        with patch("schedule.availability.Availability.objects.filter", side_effect=RuntimeError("read failed")):
            with self.assertRaises(RuntimeError):
                self.client.get("/api/availability")

    def test_audit_insert_then_failure_rolls_back_both(self):
        real_audit = availability.audit

        def failing_audit(*args, **kwargs):
            real_audit(*args, **kwargs)
            raise RuntimeError("failure after audit insert")

        with patch("schedule.availability.audit", side_effect=failing_audit):
            with self.assertRaises(RuntimeError):
                self.post()
        self.assertFalse(Availability.objects.exists())
        self.assertFalse(Audit.objects.exists())

    def test_unique_employee_week_constraint(self):
        self.post()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Availability.objects.create(employee=self.employee, week=self.week)

    def test_service_denies_privileged_and_inactive_writes(self):
        for actor in [self.owner, self.manager]:
            with self.assertRaises(services.Problem) as exc:
                availability.save(actor, self.payload)
            self.assertEqual(exc.exception.status, 403)
        self.employee.is_active = False
        with self.assertRaises(services.Problem):
            availability.save(self.employee, self.payload)

    def test_schedule_and_shifts_completely_unchanged(self):
        schedule_row = {**self.row, "employee": self.employee.pk, "kind": "custom"}
        services.save(self.manager, {**self.payload, "rows": [schedule_row]})
        services.publish(self.manager, {"week": self.week, "version": 1, "confirmed": True})
        services.save(self.manager, {"week": "2026-11-30", "version": 0, "rows": []})
        schedules, shifts = list(Schedule.objects.values()), list(Shift.objects.values())
        for version, rows in [(0, [self.row]), (1, [{**self.row, "start": "10:00"}]), (2, [])]:
            self.unlock()
            self.assertEqual(self.post({**self.payload, "version": version, "rows": rows}).status_code, 200)
        self.assertEqual(list(Schedule.objects.values()), schedules)
        self.assertEqual(list(Shift.objects.values()), shifts)
        self.assertEqual(self.client.get("/api/shifts", {"week": self.week}).json()["rows"][0]["start"], "09:00")

    def test_board_shows_every_employee_and_empty_days(self):
        self.post()
        self.client.force_login(self.manager)
        data = self.client.get("/api/availability/board").json()
        self.assertEqual(data["week"], self.week)
        people = {e["name"] for e in data["employees"]}
        self.assertEqual(people, {e.get_full_name() or e.username
                                  for e in Account.objects.filter(role="Employee", is_active=True)})
        mine = next(e for e in data["employees"] if e["id"] == self.employee.pk)
        self.assertEqual(mine["rows"], [self.row])
        self.assertEqual(next(e for e in data["employees"] if e["id"] == self.other.pk)["rows"], [])

    def test_board_permission_and_week_filter(self):
        inactive = Account.objects.create_user(username="availability-gone", role="Employee", is_active=False)
        Availability.objects.create(employee=inactive, week="2026-11-16", rows=[])
        self.client.force_login(self.manager)
        data = self.client.get("/api/availability/board?week=2026-11-16").json()
        self.assertEqual([e["id"] for e in data["employees"]],
                         [e.pk for e in Account.objects.filter(role="Employee", is_active=True)])
        self.client.force_login(self.employee)
        self.assertEqual(self.client.get("/api/availability/board").status_code, 403)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/api/availability/board?week=2026-11-16").status_code, 200)

    def test_board_page_roles(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get("/availability/").status_code, 200)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/availability/").status_code, 200)
        self.client.force_login(self.employee)
        response = self.client.get("/availability/")
        self.assertEqual((response.status_code, response.url), (302, "/my-availability/"))

    def test_first_save_locks_until_manager_reset(self):
        self.post()
        record = Availability.objects.get()
        self.assertTrue(record.locked)
        self.assertTrue(self.client.get("/api/availability").json()["locked"])
        blocked = self.post({**self.payload, "version": 1, "rows": []})
        self.assertEqual((blocked.status_code, blocked.json()["error"]), (409, "availability_locked"))
        self.assertEqual(Availability.objects.get().rows, [self.row])  # prior data untouched
        # Employees cannot reset their own week.
        denied = self.client.post("/api/availability/reset", {"employee": self.employee.pk, "week": self.week},
                                  content_type="application/json")
        self.assertEqual(denied.status_code, 403)
        # Manager reset unlocks, bumps the version and is audited.
        self.client.force_login(self.manager)
        response = self.client.post("/api/availability/reset", {"employee": self.employee.pk, "week": self.week},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        record.refresh_from_db()
        self.assertFalse(record.locked)
        self.assertEqual(record.version, 2)
        self.assertFalse(response.json()["locked"])
        log = Audit.objects.get(action="availability_reset")
        self.assertEqual((log.role, log.result), ("Manager", "reset"))
        self.assertEqual(log.details["employee_name"], "availability-alex")
        # The employee resubmits; the week locks again.
        self.client.force_login(self.employee)
        again = self.post({**self.payload, "version": 2, "rows": []})
        self.assertEqual(again.status_code, 200, again.content)
        self.assertTrue(Availability.objects.get().locked)

    def test_reset_requires_a_saved_record_and_valid_input(self):
        self.client.force_login(self.manager)
        missing = self.client.post("/api/availability/reset", {"employee": self.other.pk, "week": self.week},
                                   content_type="application/json")
        self.assertEqual((missing.status_code, missing.json()["error"]), (404, "not_found"))
        bad_week = self.client.post("/api/availability/reset", {"employee": self.employee.pk, "week": "not-a-date"},
                                    content_type="application/json")
        self.assertEqual(bad_week.status_code, 400)
        bad_employee = self.client.post("/api/availability/reset", {"employee": self.manager.pk, "week": self.week},
                                       content_type="application/json")
        self.assertEqual(bad_employee.status_code, 400)
        # Owner may reset as well.
        self.client.force_login(self.employee)
        self.post()
        self.client.force_login(self.owner)
        response = self.client.post("/api/availability/reset", {"employee": self.employee.pk, "week": self.week},
                                   content_type="application/json")
        self.assertEqual(response.status_code, 200)
