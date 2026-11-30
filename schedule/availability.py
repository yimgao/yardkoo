"""Employee availability is advisory and never writes schedules or shifts."""
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone as clock

from .models import Account, Availability
from .services import Problem, audit, version_value, week_value


def next_week():
    day = clock.localdate(timezone=ZoneInfo(settings.TIME_ZONE))
    return day - timedelta(days=(day.weekday() - settings.WEEK_START) % 7) + timedelta(days=7)


def employee_value(actor, value=None):
    if not actor.is_active or actor.role not in ("Employee", "Manager", "Owner"):
        raise Problem("forbidden", 403)
    if actor.role == "Employee":
        if value is not None and (type(value) not in (str, int) or str(value) != str(actor.pk)):
            raise Problem("forbidden", 403)
        return actor
    if type(value) not in (str, int) or not re.fullmatch(r"[0-9]+", str(value)) or len(str(value)) > 18:
        raise Problem("invalid_employee")
    employee = Account.objects.filter(pk=int(value), role="Employee").first()
    if not employee:
        raise Problem("invalid_employee")
    return employee


def validate_rows(rows, week):
    if not isinstance(rows, list) or len(rows) > 7:
        raise Problem("invalid_rows")
    clean, seen = [], set()
    zone = ZoneInfo(settings.TIME_ZONE)
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"date", "start", "end"}:
            raise Problem("invalid_rows")
        try:
            raw = row["date"]
            if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
                raise ValueError()
            day = date.fromisoformat(raw)
            if not 0 <= (day - week).days < 7:
                raise ValueError()
        except (ValueError, TypeError):
            raise Problem("invalid_date")
        start, end = row["start"], row["end"]
        if not all(isinstance(t, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t) for t in (start, end)) or start >= end:
            raise Problem("invalid_time")
        for value in (start, end):
            wall = datetime.fromisoformat(f"{day}T{value}")
            first, second = wall.replace(tzinfo=zone, fold=0), wall.replace(tzinfo=zone, fold=1)
            if first.utcoffset() != second.utcoffset() or first.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != wall:
                raise Problem("ambiguous_time")
        if day in seen:
            raise Problem("multiple_segments_pending")
        seen.add(day)
        clean.append({"date": day.isoformat(), "start": start, "end": end})
    return sorted(clean, key=lambda row: row["date"])


def serialize(record, employee, week, target):
    return {"week": str(week), "employee": employee.pk,
            "version": record.version if record else 0, "locked": bool(record.locked) if record else False,
            "rows": record.rows if record else [], "next_week": str(target)}


def board(actor, raw_week=None):
    """Managers and Owners read everyone's week availability at a glance."""
    if not actor.is_active or actor.role not in ("Manager", "Owner"):
        raise Problem("forbidden", 403)
    target = next_week()
    week = target if raw_week is None else week_value(raw_week)
    employees = (Account.objects.filter(role="Employee", is_active=True)
                 .order_by("first_name", "last_name", "username"))
    records = {r.employee_id: r for r in Availability.objects.filter(week=week)}
    return {"week": str(week), "next_week": str(target),
            "employees": [{"id": e.pk, "name": e.get_full_name() or e.username,
                           "locked": bool(records[e.pk].locked) if e.pk in records else False,
                           "rows": records[e.pk].rows if e.pk in records else []}
                          for e in employees]}


def read(actor, raw_week=None, raw_employee=None):
    employee = employee_value(actor, raw_employee)
    target = next_week()
    week = target if raw_week is None else week_value(raw_week)
    record = Availability.objects.filter(employee=employee, week=week).first()
    return serialize(record, employee, week, target)


@transaction.atomic
def save(actor, payload):
    if not actor.is_active or actor.role != "Employee":
        raise Problem("forbidden", 403)
    if not isinstance(payload, dict):
        raise Problem("invalid_json")
    if "employee" in payload:
        # A supplied identity must be the authenticated employee, never a proxy.
        if payload["employee"] is None:
            raise Problem("forbidden", 403)
        employee_value(actor, payload["employee"])
    week = week_value(payload.get("week"))
    version = version_value(payload.get("version"))
    target = next_week()
    if week != target:
        raise Problem("next_week_only")
    record = Availability.objects.select_for_update().filter(employee=actor, week=week).first()
    if record is not None and record.locked:
        # One submission per week; a manager reset is the only way back in.
        raise Problem("availability_locked", 409)
    if version != (record.version if record else 0):
        raise Problem("stale_version", 409)
    rows = validate_rows(payload.get("rows"), week)
    before = record.rows if record else []
    if record is None:
        record = Availability(employee=actor, week=week, version=0)
    record.version += 1
    record.rows = rows
    record.locked = True
    record.save()
    record.refresh_from_db()
    audit(actor, "availability_save", f"availability:{actor.pk}:{week}", "saved",
          version=record.version, before=before, after=record.rows, locked=True)
    return serialize(record, actor, week, target)


@transaction.atomic
def reset(actor, payload):
    """Manager/Owner unlock: the employee may edit and resubmit the week once more."""
    if not actor.is_active or actor.role not in ("Manager", "Owner"):
        raise Problem("forbidden", 403)
    if not isinstance(payload, dict):
        raise Problem("invalid_json")
    employee = employee_value(actor, payload.get("employee"))
    week = week_value(payload.get("week"))
    record = Availability.objects.select_for_update().filter(employee=employee, week=week).first()
    if not record:
        raise Problem("not_found", 404)
    record.locked = False
    record.version += 1
    record.save(update_fields=["locked", "version", "updated_at"])
    audit(actor, "availability_reset", f"availability:{employee.pk}:{week}", "reset",
          version=record.version, employee_name=employee.get_full_name() or employee.username)
    return serialize(record, employee, week, next_week())
