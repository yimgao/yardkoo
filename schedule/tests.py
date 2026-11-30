"""Backend contracts; Django's runner uses a separate, disposable test database."""
from concurrent.futures import ThreadPoolExecutor
import threading
import time
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.db import OperationalError, close_old_connections, connection
from django.middleware.csrf import get_token
from django.test import Client, RequestFactory, TestCase, TransactionTestCase, override_settings

from . import services
from .models import Account, Audit, Schedule, Shift


@override_settings(TIME_ZONE="America/New_York", WEEK_START=0,
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class BackendTests(TestCase):
    week = "2026-11-16"
    password = "test-only-password"

    @classmethod
    def setUpTestData(cls):
        cls.manager = Account.objects.create_user("manager", password=cls.password, role="Manager", first_name="Test", last_name="Manager")
        cls.owner = Account.objects.create_user("owner", password=cls.password, role="Owner")
        cls.alice = Account.objects.create_user("alice", password=cls.password, role="Employee")
        cls.bob = Account.objects.create_user("bob", password=cls.password, role="Employee")
        cls.inactive = Account.objects.create_user("inactive", password=cls.password, role="Employee", is_active=False)

    def setUp(self):
        self.client.force_login(self.manager)

    def row(self, employee=None, **changes):
        result = dict(employee=(employee or self.alice).pk, date=self.week,
                      start="09:00", end="17:00", kind="custom")
        result.update(changes)
        return result

    def post(self, endpoint, **changes):
        payload = dict(week=self.week, version=1)
        payload.update(changes)
        return self.client.post("/api/" + endpoint, payload, content_type="application/json")

    def save(self, rows=None, **changes):
        return self.post("schedule", **dict(dict(version=0, rows=[self.row()] if rows is None else rows), **changes))

    def publish(self, **changes):
        return self.post("publish", **dict(dict(confirmed=True), **changes))

    def error(self, response, code, status=400):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json(), {"error": code})

    def test_draft_save_reopen_and_employee_visibility_after_publish(self):
        self.assertEqual(self.client.get("/api/schedule", {"week": self.week}).json()["version"], 0)
        rows = [self.row(), self.row(self.bob, start="10:00")]
        response = self.save(rows)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version"], 1)
        fresh = Client()
        fresh.force_login(self.manager)
        self.assertEqual(fresh.get("/api/schedule", {"week": self.week}).json()["rows"], rows)
        for employee in (self.alice, self.bob):
            fresh.force_login(employee)
            self.assertEqual(fresh.get("/api/shifts", {"week": self.week}).json()["rows"], [])
        self.assertFalse(Shift.objects.exists())
        self.assertEqual(self.post("check").json()["result"], "ready")
        self.assertEqual(self.publish().json()["result"], "published")
        for employee in (self.alice, self.bob):
            fresh.force_login(employee)
            visible = fresh.get("/api/shifts", {"week": self.week}).json()["rows"]
            self.assertEqual(len(visible), 1)
            self.assertEqual(visible[0]["employee"], employee.pk)
            self.assertEqual(fresh.get(f"/api/shifts/{visible[0]['id']}").status_code, 200)
        schedule = Schedule.objects.get()
        self.assertEqual(schedule.published_by, self.manager)
        self.assertIsNotNone(schedule.published_at)

    def test_foreign_shift_404_and_query_scope_403(self):
        self.save([self.row(), self.row(self.bob)])
        self.publish()
        foreign = Shift.objects.get(employee=self.bob)
        self.client.force_login(self.alice)
        self.error(self.client.get(f"/api/shifts/{foreign.pk}"), "not_found", 404)
        self.error(self.client.get("/api/shifts/999999"), "not_found", 404)
        self.error(self.client.get("/api/shifts", {"week": self.week, "employee": self.bob.pk}), "forbidden", 403)
        self.assertEqual(len(self.client.get("/api/shifts", {"week": self.week, "employee": self.alice.pk}).json()["rows"]), 1)

    def test_employee_cannot_access_any_manager_endpoint(self):
        self.client.force_login(self.alice)
        for path in ("schedule", "audit"):
            with self.subTest(path=path):
                self.error(self.client.get("/api/" + path, {"week": self.week}), "forbidden", 403)
        for path in ("schedule", "check", "publish"):
            with self.subTest(path=path):
                self.error(self.post(path, rows=[self.row()], confirmed=True), "forbidden", 403)
        self.assertFalse(Schedule.objects.exists())
        self.assertFalse(Audit.objects.exists())

    def test_owner_has_full_workflow_and_audit_role(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.save().status_code, 200)
        self.assertEqual(self.post("check").status_code, 200)
        self.assertEqual(self.publish().status_code, 200)
        entries = self.client.get("/api/audit", {"week": self.week}).json()["entries"]
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(entry["role"] == "Owner" for entry in entries))

    def test_inactive_login_and_existing_session_denied(self):
        self.assertFalse(self.client.login(username="inactive", password=self.password))
        self.client.force_login(self.inactive)
        self.error(self.client.get("/api/me"), "authentication_required", 401)
        self.client.force_login(self.manager)
        self.manager.is_active = False
        self.manager.save(update_fields=["is_active"])
        self.error(self.post("schedule", rows=[self.row()]), "authentication_required", 401)

    def test_anonymous_api_access_denied(self):
        self.client.logout()
        for path in ("me", "schedule", "shifts", "shifts/1", "audit"):
            self.error(self.client.get("/api/" + path, {"week": self.week}), "authentication_required", 401)
        for path in ("schedule", "check", "publish"):
            self.error(self.post(path), "authentication_required", 401)

    def test_csrf_required_for_login_and_all_mutating_apis(self):
        secure = Client(enforce_csrf_checks=True)
        self.assertEqual(secure.post("/login/", {"username": "manager", "password": self.password}).status_code, 403)
        # Seed a legitimate CSRF cookie without requiring frontend templates.
        # Requests below still traverse the real session/auth/CSRF middleware.
        request = RequestFactory().get("/login/")
        token = get_token(request)
        secure.cookies["csrftoken"] = request.META["CSRF_COOKIE"]
        response = secure.post("/login/", {"username": "manager", "password": self.password, "csrfmiddlewaretoken": token})
        self.assertEqual(response.status_code, 302)
        token = secure.cookies["csrftoken"].value
        for endpoint in ("schedule", "check", "publish"):
            payload = dict(week=self.week, version=0, rows=[self.row()], confirmed=True)
            self.assertEqual(secure.post("/api/" + endpoint, payload, content_type="application/json").status_code, 403)
            self.assertEqual(secure.post("/api/" + endpoint, payload, content_type="application/json", HTTP_X_CSRFTOKEN="invalid").status_code, 403)
        self.assertFalse(Schedule.objects.exists())
        self.assertEqual(secure.post("/api/schedule", dict(week=self.week, version=0, rows=[self.row()]), content_type="application/json", HTTP_X_CSRFTOKEN=token).status_code, 200)
        for endpoint in ("check", "publish"):
            self.assertEqual(secure.post("/api/" + endpoint, dict(week=self.week, version=1, confirmed=True), content_type="application/json", HTTP_X_CSRFTOKEN=token).status_code, 200)

    def test_stale_save_check_and_publish_leave_draft_unchanged(self):
        self.save()
        self.assertEqual(self.save([self.row(start="10:00")], version=1).json()["version"], 2)
        self.error(self.save(version=1), "stale_version", 409)
        self.error(self.post("check", version=1), "stale_version", 409)
        self.error(self.publish(version=1), "stale_version", 409)
        schedule = Schedule.objects.get()
        self.assertEqual(schedule.version, 2)
        self.assertEqual(schedule.rows[0]["start"], "10:00")
        self.assertEqual(schedule.status, "draft")
        self.assertFalse(Shift.objects.exists())
        self.assertEqual(Audit.objects.filter(action="publish", result="stale_version").count(), 1)

    def test_repeated_publish_is_idempotent_without_duplicate_audits(self):
        self.save([self.row(), self.row(self.bob)])
        first = self.publish().json()
        for _ in range(3):
            again = self.publish().json()
            self.assertEqual(again["result"], "already_published")
            self.assertEqual(again["published_at"], first["published_at"])
        self.assertEqual(Shift.objects.count(), 2)
        self.assertEqual(Audit.objects.filter(action="publish").count(), 1)
        self.assertEqual(Audit.objects.count(), 2)

    def test_published_schedule_frozen(self):
        self.save()
        self.publish()
        before = Schedule.objects.values().get()
        shifts = list(Shift.objects.values())
        self.error(self.save([], version=1), "published_locked", 409)
        self.error(self.post("check"), "published_locked", 409)
        self.assertEqual(Schedule.objects.values().get(), before)
        self.assertEqual(list(Shift.objects.values()), shifts)

    def test_invalid_times(self):
        for start, end in (("9:00", "17:00"), ("24:00", "25:00"), ("09:60", "17:00"), (None, "17:00"), (900, "17:00"), ("17:00", "09:00"), ("09:00", "09:00"), ("09:00:00", "17:00")):
            with self.subTest(start=start, end=end):
                self.error(self.save([self.row(start=start, end=end)]), "invalid_time")
        self.assertFalse(Schedule.objects.exists())

    def test_invalid_dates(self):
        for value in (None, "2026-11-15", "2026-11-23", "2026-02-30", "2026-11-016", "2026-11-16T00:00:00", 20261116):
            with self.subTest(value=value):
                self.error(self.save([self.row(date=value)]), "invalid_date")

    def test_invalid_employees(self):
        for value in (None, True, str(self.alice.pk), 999999, self.manager.pk, self.owner.pk, self.inactive.pk):
            with self.subTest(value=value):
                self.error(self.save([dict(self.row(), employee=value)]), "invalid_employee")

    def test_invalid_kinds(self):
        for value in (None, "", "overnight", "Early", 1):
            with self.subTest(value=value):
                self.error(self.save([self.row(kind=value)]), "invalid_kind")

    def test_all_supported_kinds(self):
        for version, kind in enumerate(("custom", "early", "late", "full")):
            self.assertEqual(self.save([self.row(kind=kind)], version=version).status_code, 200)

    def test_invalid_rows_shape_and_limit(self):
        for rows in (None, {}, "rows", [None], [self.row()] * 501):
            with self.subTest(rows_type=type(rows).__name__):
                self.error(self.post("schedule", version=0, rows=rows), "invalid_rows")

    def test_invalid_week_and_version(self):
        for week in (None, "2026-11-17", "2026-02-30", "2026-1-5", 123):
            self.error(self.save(week=week), "invalid_week")
        for version in (None, -1, True, "0", 1.5):
            self.error(self.save(version=version), "invalid_version")

    def test_empty_draft_saves_but_cannot_check_or_publish(self):
        self.assertEqual(self.save([]).status_code, 200)
        self.error(self.post("check"), "empty_draft")
        self.error(self.publish(), "empty_draft")
        self.assertFalse(Shift.objects.exists())
        self.assertEqual(Schedule.objects.get().status, "draft")
        self.assertTrue(Audit.objects.filter(action="publish", result="empty_draft").exists())

    def test_multiple_segments_pending_including_nonoverlap(self):
        for start in ("10:00", "17:00"):
            self.error(self.save([self.row(), self.row(start=start, end="19:00")]), "multiple_segments_pending")
        self.assertEqual(self.save([self.row(), self.row(date="2026-11-17")]).status_code, 200)

    def test_dst_spring_nonexistent_and_fall_ambiguous_endpoints(self):
        for week, day, start, end in (("2026-03-02", "2026-03-08", "02:15", "04:00"), ("2026-03-02", "2026-03-08", "00:30", "02:15"), ("2026-10-26", "2026-11-01", "01:15", "03:00"), ("2026-10-26", "2026-11-01", "00:30", "01:30")):
            with self.subTest(day=day, start=start):
                self.error(self.save([self.row(date=day, start=start, end=end)], week=week), "ambiguous_time")

    def test_dst_valid_transition_day_wall_times(self):
        for week, day in (("2026-03-02", "2026-03-08"), ("2026-10-26", "2026-11-01")):
            self.assertEqual(self.save([self.row(date=day, start="03:00", end="05:00")], week=week).status_code, 200)
            self.assertEqual(self.publish(week=week).status_code, 200)
            shift = Shift.objects.get(date=day)
            self.assertEqual(shift.start.isoformat(), "03:00:00")

    def test_confirmation_must_be_literal_true_and_attempts_are_audited(self):
        self.save()
        for value in (None, False, 1, "true"):
            self.error(self.publish(confirmed=value), "confirmation_required")
        self.assertEqual(Audit.objects.filter(action="publish", result="confirmation_required").count(), 4)
        self.assertFalse(Shift.objects.exists())

    def test_publish_missing_draft_and_bad_payload_audited(self):
        self.error(self.publish(), "stale_version", 409)
        self.error(self.publish(week="invalid"), "invalid_week")
        self.error(self.publish(version=True), "invalid_version")
        self.assertEqual(Audit.objects.filter(action="publish").count(), 3)

    def test_publish_revalidates_employee_eligibility(self):
        self.save()
        Account.objects.filter(pk=self.alice.pk).update(is_active=False)
        self.error(self.post("check"), "invalid_employee")
        self.error(self.publish(), "invalid_employee")
        self.assertFalse(Shift.objects.exists())
        self.assertEqual(Schedule.objects.get().status, "draft")

    def test_publish_audit_failure_rolls_back_all_shifts_and_schedule(self):
        self.save([self.row(), self.row(self.bob)])
        before = Schedule.objects.values().get()
        with patch("schedule.services.audit", side_effect=RuntimeError("injected audit failure")):
            with self.assertRaisesRegex(RuntimeError, "injected audit failure"):
                self.publish()
        self.assertEqual(Schedule.objects.values().get(), before)
        self.assertFalse(Shift.objects.exists())
        self.assertEqual(Audit.objects.count(), 1)
        self.assertEqual(self.publish().status_code, 200)
        self.assertEqual(Shift.objects.count(), 2)

    def test_save_audit_failure_rolls_back_new_and_existing_draft(self):
        with patch("schedule.services.audit", side_effect=RuntimeError("audit failure")):
            with self.assertRaises(RuntimeError):
                self.save()
        self.assertFalse(Schedule.objects.exists())
        self.save()
        before = Schedule.objects.values().get()
        with patch("schedule.services.audit", side_effect=RuntimeError("audit failure")):
            with self.assertRaises(RuntimeError):
                self.save([], version=1)
        self.assertEqual(Schedule.objects.values().get(), before)
        self.assertEqual(Audit.objects.count(), 1)

    def test_audit_records_actor_before_after_and_version(self):
        rows = [self.row()]
        self.save(rows)
        audit = Audit.objects.get()
        self.assertEqual((audit.actor, audit.role, audit.action, audit.result), (self.manager, "Manager", "save_draft", "saved"))
        self.assertEqual(audit.details, dict(version=1, before=[], after=rows))
        self.publish()
        audit = Audit.objects.get(action="publish")
        self.assertEqual(audit.details, dict(version=1, count=1, before="draft", after="published"))

    def test_employee_directory_excludes_privileged_and_inactive_users(self):
        response = self.client.get("/api/schedule", {"week": self.week}).json()
        self.assertEqual({row["id"] for row in response["employees"]}, {self.alice.pk, self.bob.pk})

    def test_wrong_methods_and_invalid_json(self):
        for path in ("check", "publish"):
            self.error(self.client.get("/api/" + path), "method_not_allowed", 405)
        for body in ("{", "[]", "null", '"text"'):
            self.error(self.client.post("/api/schedule", body, content_type="application/json"), "invalid_json")

    def test_adjacent_week_isolation(self):
        self.save()
        self.publish()
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get("/api/shifts", {"week": "2026-11-23"}).json()["rows"], [])


@override_settings(TIME_ZONE="America/New_York", WEEK_START=0)
class ConcurrentPublishTests(TransactionTestCase):
    """Real independent connections; shared-memory SQLite lock retries are explicit.

    SQLite shared-cache SQLITE_LOCKED does not honor busy_timeout. Retrying only
    that transient DB exception tests atomic/idempotent service behavior, not an
    HTTP-level retry guarantee. No production database is opened by these tests.
    """

    def test_concurrent_repeated_publish_has_one_committed_result(self):
        manager = Account.objects.create_user("concurrent-manager", role="Manager")
        employee = Account.objects.create_user("concurrent-employee", role="Employee")
        services.save(manager, dict(week="2026-11-16", version=0, rows=[dict(employee=employee.pk, date="2026-11-16", start="09:00", end="17:00", kind="custom")]))
        barrier = threading.Barrier(4)

        def worker():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                for attempt in range(100):
                    try:
                        actor = Account.objects.get(pk=manager.pk)
                        return services.publish(actor, dict(week="2026-11-16", version=1, confirmed=True))["result"]
                    except OperationalError as exc:
                        if "locked" not in str(exc).lower() or attempt == 99:
                            raise
                        time.sleep(0.01)
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: worker(), range(4)))
        self.assertEqual(results.count("published"), 1)
        self.assertEqual(results.count("already_published"), 3)
        self.assertEqual(Shift.objects.count(), 1)
        self.assertEqual(Audit.objects.filter(action="publish", result="published").count(), 1)
        self.assertEqual(Schedule.objects.get().status, "published")


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class LoginThrottleTests(TestCase):
    """Ten failed sign-ins for one username and address lock the account out
    for the window — even a correct password is refused until it expires."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.password = "test-only-password"
        self.user = Account.objects.create_user("throttle-target", password=self.password, role="Employee")

    def post(self, password):
        return self.client.post("/login/", {"username": "throttle-target", "password": password})

    def test_ten_failures_then_lockout_even_with_the_correct_password(self):
        for attempt in range(settings.LOGIN_FAILURE_LIMIT):
            response = self.post("wrong")
            self.assertEqual(response.status_code, 200, attempt)  # normal error page
            self.assertIn(b"Sign-in failed", response.content)
        locked = self.post(self.password)  # correct password, still refused
        self.assertEqual(locked.status_code, 429)
        self.assertIn(b"Too many attempts", locked.content)
        self.assertFalse(Audit.objects.filter(action="login").exists())  # no noisy logging added

    def test_window_expiry_restores_sign_in(self):
        for _ in range(settings.LOGIN_FAILURE_LIMIT):
            self.post("wrong")
        self.assertEqual(self.post(self.password).status_code, 429)
        cache.clear()  # simulate the 15-minute window expiring
        response = self.post(self.password)
        self.assertEqual(response.status_code, 302)

    def test_successful_sign_in_clears_the_failure_counter(self):
        for _ in range(settings.LOGIN_FAILURE_LIMIT - 1):
            self.post("wrong")
        self.assertEqual(self.post(self.password).status_code, 302)
        self.client.logout()  # exercise the anonymous flow again
        # The counter restarted: nine fresh failures still leave a working login.
        for _ in range(settings.LOGIN_FAILURE_LIMIT - 1):
            self.assertEqual(self.post("wrong").status_code, 200)
        self.assertEqual(self.post(self.password).status_code, 302)
        self.client.logout()
        for _ in range(settings.LOGIN_FAILURE_LIMIT):
            self.post("wrong")
        self.assertEqual(self.post(self.password).status_code, 429)

    def test_other_users_and_addresses_are_unaffected(self):
        for _ in range(settings.LOGIN_FAILURE_LIMIT):
            self.post("wrong")
        other = Account.objects.create_user("throttle-other", password=self.password, role="Employee")
        response = self.client.post("/login/", {"username": "throttle-other", "password": self.password})
        self.assertEqual(response.status_code, 302)
