"""Employee accounts: Owner and Manager create, read, update, reset passwords and deactivate.

Employees are never hard-deleted: shifts, submissions and audit rows refer to them.
Deactivation is the delete operation. Passwords are never written to the audit log,
and a password reset ends the employee's existing sign-ins.
"""
import re

from django.contrib.sessions.models import Session
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from .models import Account, Audit
from .services import Problem

USERNAME = re.compile(r"[A-Za-z0-9._-]{3,30}")
MIN_PASSWORD = 10
NAME_MAX = 60


def manager_actor(actor):
    if not actor.is_active or actor.role not in ("Owner", "Manager"):
        raise Problem("forbidden", 403)
    return actor


def manageable_roles(actor):
    """Owner manages Managers and Employees; Manager manages Employees only."""
    manager_actor(actor)
    return ("Employee", "Manager") if actor.role == "Owner" else ("Employee",)


def _name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > NAME_MAX:
        raise Problem("invalid_name")
    return value.strip()


def _record(actor, action, account, result):
    Audit.objects.create(actor=actor, role=actor.role, action=action,
                         object=f"account:{account.pk}", result=result,
                         details={"username": account.username, "active": account.is_active})


def employee_data(account):
    return {"id": account.pk, "username": account.username, "first_name": account.first_name,
            "last_name": account.last_name, "role": account.role, "active": account.is_active}


def list_data(actor):
    accounts = Account.objects.filter(role__in=manageable_roles(actor)).order_by("role", "first_name", "last_name", "username")
    return {"employees": [employee_data(a) for a in accounts]}


@transaction.atomic
def _username(value, exclude_pk=None):
    if not isinstance(value, str) or not USERNAME.fullmatch(value):
        raise Problem("invalid_username")
    if Account.objects.filter(username__iexact=value).exclude(pk=exclude_pk).exists():
        raise Problem("username_taken", 409)
    return value


def _password(value):
    if not isinstance(value, str) or len(value) < MIN_PASSWORD:
        raise Problem("weak_password")
    return value


def _positive_id(value):
    if type(value) is not int or value < 1:
        raise Problem("invalid_request")
    return value


def _employee(actor, pk):
    account = Account.objects.select_for_update().filter(pk=pk, role__in=manageable_roles(actor)).first()
    if not account:
        raise Problem("not_found", 404)
    return account


def read_employee(actor, pk):
    account = Account.objects.filter(pk=pk, role__in=manageable_roles(actor)).first()
    if not account:
        raise Problem("not_found", 404)
    return employee_data(account)


@transaction.atomic
def update_employee(actor, payload):
    manager_actor(actor)
    account = _employee(actor, _positive_id(payload.get("id")))
    changes = {}
    if "first_name" in payload:
        changes["first_name"] = _name(payload["first_name"])
    if "last_name" in payload:
        changes["last_name"] = _name(payload["last_name"])
    if "username" in payload:
        changes["username"] = _username(payload.get("username"), exclude_pk=account.pk)
    if not changes:
        raise Problem("invalid_request")
    for field, value in changes.items():
        setattr(account, field, value)
    try:
        with transaction.atomic():
            account.save(update_fields=list(changes))
    except IntegrityError:
        raise Problem("username_taken", 409)
    Audit.objects.create(actor=actor, role=actor.role, action="account_update",
                         object=f"account:{account.pk}", result="updated",
                         details={"fields": sorted(changes), "username": account.username})
    return employee_data(account)


@transaction.atomic
def reset_password(actor, payload):
    manager_actor(actor)
    account = _employee(actor, _positive_id(payload.get("id")))
    password = _password(payload.get("password"))
    account.set_password(password)
    account.save(update_fields=["password"])
    ended = _end_sessions(account.pk)
    Audit.objects.create(actor=actor, role=actor.role, action="account_password_reset",
                         object=f"account:{account.pk}", result="reset",
                         details={"sessions_ended": ended, "username": account.username})
    return employee_data(account)


def _end_sessions(pk):
    ended = 0
    for session in Session.objects.filter(expire_date__gt=timezone.now()):
        if str(session.get_decoded().get("_auth_user_id")) == str(pk):
            session.delete()
            ended += 1
    return ended


@transaction.atomic
def create_employee(actor, payload):
    role = payload.get("role", "Employee")
    if role not in manageable_roles(actor):
        raise Problem("forbidden", 403)
    username = _username(payload.get("username"))
    first, last = _name(payload.get("first_name")), _name(payload.get("last_name"))
    password = _password(payload.get("password"))
    try:
        with transaction.atomic():
            account = Account(username=username, first_name=first, last_name=last, role=role)
            account.set_password(password)
            account.save()
    except IntegrityError:
        raise Problem("username_taken", 409)
    _record(actor, "account_create", account, "created")
    return employee_data(account)


@transaction.atomic
def set_active(actor, payload):
    manager_actor(actor)
    pk, active = payload.get("id"), payload.get("active")
    if type(pk) is not int or type(active) is not bool:
        raise Problem("invalid_request")
    account = Account.objects.select_for_update().filter(pk=pk, role__in=manageable_roles(actor)).first()
    if not account:
        raise Problem("not_found", 404)
    account.is_active = active
    account.save(update_fields=["is_active"])
    _record(actor, "account_activate" if active else "account_deactivate", account,
            "active" if active else "deactivated")
    return employee_data(account)


@transaction.atomic
def delete_employee(actor, payload):
    """Hard delete only a deactivated account with no history; otherwise keep it deactivated."""
    manager_actor(actor)
    account = _employee(actor, _positive_id(payload.get("id")))
    if account.is_active:
        raise Problem("deactivate_first", 409)
    username, pk = account.username, account.pk
    try:
        with transaction.atomic():
            _end_sessions(pk)
            account.delete()
    except ProtectedError:
        raise Problem("has_history", 409)
    Audit.objects.create(actor=actor, role=actor.role, action="account_delete",
                         object=f"account:{pk}", result="deleted", details={"username": username})
    return {"id": pk, "deleted": True}
