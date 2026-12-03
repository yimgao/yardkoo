"""Employee accounts: Owner and Manager create and deactivate Employee accounts."""
from django.contrib.auth import authenticate
from django.test import Client, TestCase

from .models import Account, Audit


class EmployeeAccountTests(TestCase):
    PASSWORD = "first-pass-2026"

    @classmethod
    def setUpTestData(cls):
        cls.manager = Account.objects.create_user("manager.test", password="x", role="Manager", first_name="M", last_name="P")
        cls.owner = Account.objects.create_user("owner.test", password="x", role="Owner", first_name="O", last_name="C")
        cls.employee = Account.objects.create_user("alex.test", password="x", role="Employee", first_name="A", last_name="R")

    def post(self, actor, payload):
        client = Client()
        client.force_login(actor)
        return client.post("/api/accounts", payload, content_type="application/json")

    def create(self, actor=None, **overrides):
        payload = {"action": "create", "first_name": "Sam", "last_name": "Lin", "username": "sam.new",
                   "password": self.PASSWORD}
        payload.update(overrides)
        return self.post(actor or self.manager, payload)

    def test_manager_creates_employee_who_can_sign_in(self):
        response = self.create()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["username"], "sam.new")
        account = Account.objects.get(username="sam.new")
        self.assertEqual(account.role, "Employee")
        self.assertTrue(authenticate(username="sam.new", password=self.PASSWORD))

    def test_owner_can_create_and_password_is_not_logged(self):
        self.assertEqual(self.create(actor=self.owner).status_code, 200)
        record = Audit.objects.get(action="account_create")
        self.assertEqual(record.role, "Owner")
        self.assertNotIn(self.PASSWORD, str(record.details))

    def test_employee_cannot_list_or_create(self):
        self.assertEqual(self.post(self.employee, {"action": "create"}).status_code, 403)
        self.assertEqual(Client().get("/api/accounts").status_code, 401)
        client = Client()
        client.force_login(self.employee)
        self.assertEqual(client.get("/api/accounts").status_code, 403)

    def test_duplicate_username_is_case_insensitive(self):
        self.assertEqual(self.create().status_code, 200)
        response = self.create(username="SAM.NEW")
        self.assertEqual((response.status_code, response.json()["error"]), (409, "username_taken"))

    def test_invalid_username_name_and_short_password_are_rejected(self):
        for overrides, error in [({"username": "a b"}, "invalid_username"),
                                 ({"username": "ab"}, "invalid_username"),
                                 ({"first_name": "   "}, "invalid_name"),
                                 ({"password": "short"}, "weak_password")]:
            response = self.create(**overrides)
            self.assertEqual((response.status_code, response.json()["error"]), (400, error), overrides)
        self.assertFalse(Account.objects.filter(username="sam.new").exists())

    def test_deactivate_blocks_sign_in_and_reactivate_restores_it(self):
        self.create()
        account = Account.objects.get(username="sam.new")
        deactivated = self.post(self.manager, {"action": "set_active", "id": account.pk, "active": False})
        self.assertEqual(deactivated.status_code, 200)
        self.assertIsNone(authenticate(username="sam.new", password=self.PASSWORD))
        self.assertEqual(self.post(self.manager, {"action": "set_active", "id": account.pk, "active": True}).status_code, 200)
        self.assertTrue(authenticate(username="sam.new", password=self.PASSWORD))
        self.assertEqual(Audit.objects.filter(action="account_deactivate").count(), 1)

    def test_only_employee_accounts_can_be_changed_here(self):
        response = self.post(self.manager, {"action": "set_active", "id": self.owner.pk, "active": False})
        self.assertEqual((response.status_code, response.json()["error"]), (404, "not_found"))
        self.assertTrue(Account.objects.get(pk=self.owner.pk).is_active)

    def test_owner_lists_employees_and_managers_but_not_owners(self):
        client = Client()
        client.force_login(self.owner)
        names = [row["username"] for row in client.get("/api/accounts").json()["employees"]]
        self.assertEqual(names, ["alex.test", "manager.test"])

    def test_manager_lists_and_changes_employees_only(self):
        client = Client()
        client.force_login(self.manager)
        names = [row["username"] for row in client.get("/api/accounts").json()["employees"]]
        self.assertEqual(names, ["alex.test"])
        response = self.post(self.manager, {"action": "set_active", "id": self.manager.pk, "active": False})
        self.assertEqual(response.json()["error"], "not_found")

    def test_owner_creates_manager_and_manager_cannot(self):
        response = self.create(actor=self.owner, role="Manager", username="jordan.mgr")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Account.objects.get(username="jordan.mgr").role, "Manager")
        self.assertEqual(self.create(actor=self.manager, role="Manager", username="other.mgr").status_code, 403)
        self.assertEqual(self.create(actor=self.owner, role="Owner", username="other.owner").status_code, 403)

    def test_owner_deactivates_manager_and_reset_is_limited_by_role(self):
        self.create(actor=self.owner, role="Manager", username="jordan.mgr")
        manager = Account.objects.get(username="jordan.mgr")
        response = self.post(self.owner, {"action": "set_active", "id": manager.pk, "active": False})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(authenticate(username="jordan.mgr", password=self.PASSWORD))
        self.assertEqual(self.post(self.manager, {"action": "reset_password", "id": manager.pk, "password": "long-enough-pass"}).json()["error"], "not_found")
        self.assertEqual(self.post(self.owner, {"action": "reset_password", "id": manager.pk, "password": "long-enough-pass"}).status_code, 200)

    def test_read_one_employee_and_non_employee_is_not_found(self):
        self.create()
        account = Account.objects.get(username="sam.new")
        client = Client()
        client.force_login(self.manager)
        self.assertEqual(client.get(f"/api/accounts?id={account.pk}").json()["username"], "sam.new")
        self.assertEqual(client.get(f"/api/accounts?id={self.owner.pk}").status_code, 404)
        self.assertEqual(client.get("/api/accounts?id=abc").status_code, 404)

    def test_update_name_and_username_with_conflict_and_audit(self):
        self.create()
        account = Account.objects.get(username="sam.new")
        response = self.post(self.manager, {"action": "update", "id": account.pk, "first_name": "Samuel", "username": "sam.updated"})
        self.assertEqual(response.status_code, 200, response.content)
        account.refresh_from_db()
        self.assertEqual((account.first_name, account.username), ("Samuel", "sam.updated"))
        taken = self.post(self.manager, {"action": "update", "id": account.pk, "username": "ALEX.TEST"})
        self.assertEqual((taken.status_code, taken.json()["error"]), (409, "username_taken"))
        record = Audit.objects.get(action="account_update")
        self.assertEqual(sorted(record.details["fields"]), ["first_name", "username"])

    def test_update_rejects_non_employee_empty_and_bad_ids(self):
        target = self.employee.pk
        self.assertEqual(self.post(self.manager, {"action": "update", "id": self.owner.pk, "first_name": "X"}).json()["error"], "not_found")
        self.assertEqual(self.post(self.manager, {"action": "update", "id": target}).json()["error"], "invalid_request")
        self.assertEqual(self.post(self.manager, {"action": "update", "id": "5", "first_name": "X"}).json()["error"], "invalid_request")

    def test_reset_password_replaces_old_password_and_ends_existing_sessions(self):
        self.create()
        account = Account.objects.get(username="sam.new")
        session_client = Client()
        self.assertTrue(session_client.login(username="sam.new", password=self.PASSWORD))
        self.assertEqual(session_client.get("/api/me").status_code, 200)
        new_password = "second-pass-2026"
        response = self.post(self.manager, {"action": "reset_password", "id": account.pk, "password": new_password})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(authenticate(username="sam.new", password=self.PASSWORD))
        self.assertTrue(authenticate(username="sam.new", password=new_password))
        self.assertNotEqual(session_client.get("/api/me").status_code, 200)
        record = Audit.objects.get(action="account_password_reset")
        self.assertEqual(record.details["sessions_ended"], 1)
        self.assertNotIn(new_password, str(record.details))

    def test_reset_password_validates_and_is_employee_only(self):
        self.create()
        account = Account.objects.get(username="sam.new")
        self.assertEqual(self.post(self.manager, {"action": "reset_password", "id": account.pk, "password": "short"}).json()["error"], "weak_password")
        self.assertEqual(self.post(self.manager, {"action": "reset_password", "id": self.owner.pk, "password": "long-enough-pass"}).json()["error"], "not_found")
        self.assertEqual(self.post(self.employee, {"action": "reset_password", "id": account.pk, "password": "long-enough-pass"}).status_code, 403)

    def test_delete_only_deactivated_accounts_without_history(self):
        self.create()
        account = Account.objects.get(username="sam.new")
        self.assertEqual(self.post(self.manager, {"action": "delete", "id": account.pk}).json()["error"], "deactivate_first")
        self.post(self.manager, {"action": "set_active", "id": account.pk, "active": False})
        response = self.post(self.manager, {"action": "delete", "id": account.pk})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Account.objects.filter(pk=account.pk).exists())
        self.assertTrue(Audit.objects.filter(action="account_delete", result="deleted").exists())

    def test_account_with_history_cannot_be_deleted(self):
        self.create()
        account = Account.objects.get(username="sam.new")
        Audit.objects.create(actor=account, role="Employee", action="sidework_submit", object="assignment:1", result="submitted")
        self.post(self.manager, {"action": "set_active", "id": account.pk, "active": False})
        response = self.post(self.manager, {"action": "delete", "id": account.pk})
        self.assertEqual((response.status_code, response.json()["error"]), (409, "has_history"))
        self.assertTrue(Account.objects.filter(pk=account.pk, is_active=False).exists())

    def test_manager_cannot_delete_manager_accounts(self):
        self.create(actor=self.owner, role="Manager", username="jordan.mgr")
        manager = Account.objects.get(username="jordan.mgr")
        self.post(self.owner, {"action": "set_active", "id": manager.pk, "active": False})
        self.assertEqual(self.post(self.manager, {"action": "delete", "id": manager.pk}).json()["error"], "not_found")
        self.assertEqual(self.post(self.owner, {"action": "delete", "id": manager.pk}).status_code, 200)


class BootstrapOwnerTests(TestCase):
    """The first production account comes from the command line, not the UI."""

    def run_command(self, username="first.owner", password="long-bootstrap-pass"):
        from unittest.mock import patch
        from django.core.management import call_command
        import io
        buffer = io.StringIO()
        with patch("sys.stdin", io.StringIO(password + "\n")):
            call_command("bootstrap_owner", "--username", username,
                         "--first-name", "Morgan", "--last-name", "Chen",
                         "--password-stdin", stdout=buffer)
        return buffer.getvalue()

    def test_creates_a_sign_in_capable_owner_with_a_system_audit_row(self):
        out = self.run_command()
        self.assertIn("Created owner", out)
        owner = Account.objects.get(username="first.owner")
        self.assertEqual(owner.role, "Owner")
        self.assertTrue(self.client.login(username="first.owner", password="long-bootstrap-pass"))
        record = Audit.objects.get(action="account_create", result="bootstrap")
        self.assertEqual(record.details, {"username": "first.owner"})

    def test_rejects_duplicates_weak_passwords_and_bad_usernames(self):
        import io
        from unittest.mock import patch
        from django.core.management import call_command
        from django.core.management.base import CommandError
        self.run_command()
        def failing_call(username, password):
            with patch("sys.stdin", io.StringIO(password + "\n")):
                call_command("bootstrap_owner", "--username", username,
                             "--first-name", "M", "--last-name", "C", "--password-stdin")
        with self.assertRaises(CommandError):
            failing_call("FIRST.OWNER", "long-bootstrap-pass")
        with self.assertRaises(CommandError):
            failing_call("second.owner", "short")
        with self.assertRaises(CommandError):
            failing_call("bad name!", "long-bootstrap-pass")
        self.assertEqual(Account.objects.filter(username__startswith="").count(),
                         Account.objects.filter(role="Owner", username="first.owner").count())
