"""Shift-type times, reusable shift templates and week templates for scheduling.

Templates copy scheduling arrangements only: applying a week template adds
shifts to empty cells of a draft week, never overwrites existing rows, never
publishes anything and never touches Sidework, submissions, reviews or
reminders. Availability in previews is advisory; business rules stay unchanged.
"""
import re
from datetime import datetime, date, timedelta

from django.db import transaction

from .models import (Account, Availability, Schedule, ShiftTemplate, ShiftTypeTime,
                     WeekTemplate)
from .services import Problem, audit, serialize, validate_rows, week_value

KINDS = ("early", "late", "full")


def time_value(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise Problem("invalid_time")
    return value


def _clock(value):
    return datetime.strptime(value, "%H:%M").time()


def planner_actor(actor):
    if not actor.is_active or actor.role not in ("Manager", "Owner"):
        raise Problem("forbidden", 403)
    return actor


def _display(person):
    return (person.get_full_name() or person.username) if person else None


# ---------------------------------------------------------------- shift type times

def types_data(actor):
    if not actor.is_active:
        raise Problem("forbidden", 403)
    rows = {row.kind: row for row in ShiftTypeTime.objects.all()}
    return {"types": [{"kind": kind,
                       "start": rows[kind].start.strftime("%H:%M") if kind in rows else None,
                       "end": rows[kind].end.strftime("%H:%M") if kind in rows else None,
                       "fri_sat": _fri_sat(rows[kind]) if kind in rows else None,
                       "is_demo": rows[kind].is_demo if kind in rows else False}
                      for kind in KINDS]}


def _fri_sat(row):
    if not row.fri_sat_start:
        return None
    return {"start": row.fri_sat_start.strftime("%H:%M"), "end": row.fri_sat_end.strftime("%H:%M")}


@transaction.atomic
def save_type(actor, payload):
    planner_actor(actor)
    kind = payload.get("kind")
    if kind not in KINDS:
        raise Problem("invalid_kind")
    start = time_value(payload.get("start"))
    end = time_value(payload.get("end"))
    if end <= start:
        raise Problem("invalid_time")
    fs_start, fs_end = payload.get("fri_sat_start") or None, payload.get("fri_sat_end") or None
    if bool(fs_start) != bool(fs_end):
        raise Problem("invalid_time")
    if fs_start:
        fs_start, fs_end = time_value(fs_start), time_value(fs_end)
        if fs_end <= fs_start:
            raise Problem("invalid_time")
    record = ShiftTypeTime.objects.filter(kind=kind).first() or ShiftTypeTime(kind=kind)
    record.start, record.end, record.is_demo, record.updated_by = start, end, False, actor
    record.fri_sat_start, record.fri_sat_end = _clock(fs_start) if fs_start else None, _clock(fs_end) if fs_end else None
    record.save()
    audit(actor, "shift_type_save", f"shift_type:{kind}", "saved",
          kind=kind, start=start, end=end, fri_sat=[fs_start, fs_end], demo=False)
    return {"kind": kind, "start": start, "end": end, "fri_sat": _fri_sat(record), "is_demo": False}


# ---------------------------------------------------------------- shift templates

def shift_templates_data(actor):
    planner_actor(actor)
    return {"items": [{"id": row.pk, "name": row.name,
                       "start": row.start.strftime("%H:%M"), "end": row.end.strftime("%H:%M"),
                       "created_by": _display(row.created_by), "active": row.active}
                      for row in ShiftTemplate.objects.order_by("id")]}


@transaction.atomic
def save_shift_template(actor, payload):
    planner_actor(actor)
    action = payload.get("action")
    if action == "create":
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise Problem("invalid_name")
        start, end = time_value(payload.get("start")), time_value(payload.get("end"))
        if end <= start:
            raise Problem("invalid_time")
        try:
            template = ShiftTemplate.objects.create(name=name.strip(),
                                                    start=_clock(start), end=_clock(end),
                                                    created_by=actor)
        except Exception:
            raise Problem("duplicate_name", 409)
        result = "created"
    elif action == "deactivate":
        template = ShiftTemplate.objects.filter(pk=payload.get("id")).first()
        if not template:
            raise Problem("invalid_id")
        template.active = False
        template.save(update_fields=["active"])
        result = "deactivated"
    else:
        raise Problem("invalid_action")
    audit(actor, "shift_template_save", f"shift_template:{template.pk}", result,
          name=template.name, start=template.start.strftime("%H:%M"),
          end=template.end.strftime("%H:%M"), active=template.active)
    return {"id": template.pk, "name": template.name, "active": template.active}


# ---------------------------------------------------------------- week templates

def week_templates_data(actor):
    planner_actor(actor)
    return {"items": [{"id": row.pk, "name": row.name, "rows": len(row.rows),
                       "created_by": _display(row.created_by), "active": row.active,
                       "created_at": row.created_at.isoformat()}
                      for row in WeekTemplate.objects.filter(active=True).order_by("-id")]}


def _snapshot_rows(schedule, week):
    """Convert absolute saved rows into day offsets relative to the source week."""
    snapshot = []
    for row in schedule.rows:
        try:
            offset = (date.fromisoformat(row["date"]) - week).days
        except (KeyError, TypeError, ValueError):
            raise Problem("invalid_rows")
        if not 0 <= offset < 7:
            raise Problem("invalid_rows")
        snapshot.append({"day_offset": offset, "employee": row["employee"],
                         "kind": row.get("kind"), "start": row["start"], "end": row["end"]})
    return snapshot


@transaction.atomic
def save_week_template(actor, payload):
    planner_actor(actor)
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise Problem("invalid_name")
    week = week_value(payload.get("week"))
    schedule = Schedule.objects.filter(week=week).first()
    if not schedule or not schedule.rows:
        raise Problem("empty_week", 409)
    snapshot = _snapshot_rows(schedule, week)
    try:
        template = WeekTemplate.objects.create(name=name.strip(), rows=snapshot,
                                               created_by=actor)
    except Exception:
        raise Problem("duplicate_name", 409)
    audit(actor, "week_template_save", f"week_template:{template.pk}", "created",
          name=template.name, source_week=str(week), shifts=len(snapshot))
    return {"id": template.pk, "name": template.name, "rows": len(snapshot)}


def _preview(template, week, target):
    """Classify each template row against the target draft without writing anything."""
    existing = {(row["employee"], row["date"]): row for row in (target.rows if target else [])}
    active_ids = set(Account.objects.filter(role="Employee", is_active=True).values_list("id", flat=True))
    names = {person.pk: _display(person)
             for person in Account.objects.filter(role="Employee")}
    availability = {}
    for record in Availability.objects.filter(week=week):
        availability[record.employee_id] = {row["date"]: row for row in record.rows}
    additions, occupied, unavailable, mismatched = [], [], [], []
    for row in template.rows:
        offset = row.get("day_offset")
        employee = row.get("employee")
        if not isinstance(offset, int) or not 0 <= offset < 7 or type(employee) is not int:
            raise Problem("invalid_rows")
        date = week + timedelta(days=offset)
        item = {"employee": employee, "employee_name": names.get(employee, str(employee)),
                "date": str(date), "kind": row.get("kind", "custom"),
                "start": row["start"], "end": row["end"]}
        if employee not in active_ids:
            unavailable.append(item)
        elif (employee, str(date)) in existing:
            occupied.append(item)
        else:
            additions.append(item)
            available = availability.get(employee, {}).get(str(date))
            if not available:
                mismatched.append({**item, "reason": "not_provided"})
            elif not (available["start"] <= row["start"] and row["end"] <= available["end"]):
                mismatched.append({**item, "reason": "outside_availability",
                                  "available": f'{available["start"]} – {available["end"]}'})
    return additions, occupied, unavailable, mismatched


def preview_week_template(actor, payload):
    planner_actor(actor)
    template = WeekTemplate.objects.filter(pk=payload.get("id"), active=True).first()
    if not template:
        raise Problem("invalid_id")
    week = week_value(payload.get("week"))
    target = Schedule.objects.filter(week=week).first()
    if target and target.status == "published":
        raise Problem("published_locked", 409)
    additions, occupied, unavailable, mismatched = _preview(template, week, target)
    return {"template": {"id": template.pk, "name": template.name},
            "week": str(week),
            "version": target.version if target else 0,
            "additions": additions, "occupied": occupied,
            "unavailable": unavailable, "mismatched": mismatched}


@transaction.atomic
def apply_week_template(actor, payload):
    planner_actor(actor)
    template = WeekTemplate.objects.filter(pk=payload.get("id"), active=True).first()
    if not template:
        raise Problem("invalid_id")
    week = week_value(payload.get("week"))
    target = Schedule.objects.select_for_update().filter(week=week).first()
    if target and target.status == "published":
        raise Problem("published_locked", 409)
    if (payload.get("version") if isinstance(payload.get("version"), int) else -1) != \
            (target.version if target else 0):
        raise Problem("stale_version", 409)
    additions, occupied, unavailable, _ = _preview(template, week, target)
    if not additions:
        # Repeating an apply never duplicates shifts or bumps the version.
        return {"result": "no_additions", "applied": 0,
                "schedule": serialize(target, week), "occupied": len(occupied),
                "unavailable": len(unavailable)}
    rows = [dict(employee=row["employee"], date=str(row["date"]), kind=row["kind"],
                 start=row["start"], end=row["end"]) for row in additions]
    existing = [dict(row) for row in (target.rows if target else [])]
    merged = existing + rows
    clean = validate_rows(merged, week)
    if not target:
        target = Schedule(week=week, version=0)
    target.version += 1
    target.rows = clean
    target.save()
    audit(actor, "week_template_apply", f"week_template:{template.pk}", "applied",
          target_week=str(week), version=target.version, applied=len(rows),
          occupied=len(occupied), unavailable=len(unavailable))
    return {"result": "applied", "applied": len(rows), "schedule": serialize(target, week)}


@transaction.atomic
def deactivate_week_template(actor, payload):
    planner_actor(actor)
    template = WeekTemplate.objects.filter(pk=payload.get("id")).first()
    if not template:
        raise Problem("invalid_id")
    template.active = False
    template.save(update_fields=["active"])
    audit(actor, "week_template_save", f"week_template:{template.pk}", "deactivated",
          name=template.name)
    return {"id": template.pk, "active": False}
