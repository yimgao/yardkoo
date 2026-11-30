"""Owner overview: pending Sidework items, scheduled hours, audit filtering, reminders.

Everything here is derived from existing records and never written back. The
only write is the in-app Reminder, which records its own audit trail and never
changes schedules, assignments, submissions or reviews.
"""
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Max

from .activity import action_options, describe
from django.db.models import F
from django.utils import timezone as clock

from .models import (Account, Assignment, AssignmentRun, Audit, Reminder, Review,
                     Shift, Submission)
from .services import Problem, audit
from .sidework import date_value, positive_id

PAGE_SIZE = 50
MAX_RANGE_DAYS = 31
TODO_CAP = 100


def owner_actor(actor):
    if not actor.is_active or actor.role != "Owner":
        raise Problem("forbidden", 403)
    return actor


def manager_actor(actor):
    if not actor.is_active or actor.role != "Manager":
        raise Problem("forbidden", 403)
    return actor


def display(person):
    return (person.get_full_name() or person.username) if person else None


def default_range():
    today = clock.localdate()
    start = today - timedelta(days=(today.weekday() - settings.WEEK_START) % 7)
    return start, start + timedelta(days=6)


def range_values(raw_from, raw_to):
    start = date_value(raw_from)
    end = date_value(raw_to)
    if end < start:
        raise Problem("invalid_range")
    if (end - start).days > MAX_RANGE_DAYS:
        raise Problem("range_too_long")
    return start, end


def audit_range(raw_from, raw_to):
    if raw_from is None and raw_to is None:
        return default_range()
    if raw_from is None or raw_to is None:
        raise Problem("invalid_range")
    return range_values(raw_from, raw_to)


# ---------------------------------------------------------------- todo items

def _status(assignment, latest, reviews):
    if assignment.employee_id is None:
        return "unassigned"
    submission = latest.get(assignment.pk)
    if submission is None:
        return "assigned"
    review = reviews.get(submission.pk)
    if review is None:
        return "submitted"
    return review.decision


def _assignment_item(assignment, status):
    name = display(assignment.employee) if assignment.employee_id else None
    return {
        "type": "assignment", "key": f"assignment:{assignment.pk}", "id": assignment.pk,
        "date": str(assignment.date), "section": assignment.section_name, "slot": assignment.slot,
        "title": assignment.title, "employee": assignment.employee_id, "employee_name": name,
        "status": status,
        "label": f"{assignment.date} · {assignment.section_name} · {assignment.slot} · "
                 f"{assignment.title} · {name or 'unassigned'}",
        "link": f"/sidework/?date={assignment.date}" if status == "unassigned"
                else f"/reviews/?assignment={assignment.pk}",
    }


def _run_item(run):
    return {
        "type": "day", "key": f"day:{run.date}", "id": None, "date": str(run.date),
        "section": None, "slot": None, "title": None, "employee": None, "employee_name": None,
        "status": "failed",
        "label": f"{run.date} · assignment failed · {(run.error or '')[:80]}",
        "link": f"/sidework/?date={run.date}",
    }


def _bounded(items):
    return {"total": len(items), "items": items[:TODO_CAP]}


def todo_data(actor, start, end):
    unassigned = list(Assignment.objects.filter(date__gte=start, date__lte=end,
                                               employee__isnull=True).order_by("date", "id"))
    failed = list(AssignmentRun.objects.filter(date__gte=start, date__lte=end,
                                               status="failed").order_by("date", "id"))
    candidates = list(Assignment.objects.filter(date__gte=start, date__lte=end,
                                                submissions__isnull=False)
                      .order_by("date", "id").distinct())
    latest = {}
    for submission in Submission.objects.filter(assignment__in=candidates).order_by("assignment_id", "-version"):
        latest.setdefault(submission.assignment_id, submission)
    reviews = {r.submission_id: r for r in Review.objects.filter(submission__in=list(latest.values()))}
    submitted, returned = [], []
    for assignment in candidates:
        status = _status(assignment, latest, reviews)
        if status == "submitted":
            submitted.append(_assignment_item(assignment, status))
        elif status == "returned":
            returned.append(_assignment_item(assignment, status))
    groups = {"unassigned": _bounded([_assignment_item(a, "unassigned") for a in unassigned]),
              "failed": _bounded([_run_item(r) for r in failed]),
              "submitted": _bounded(submitted),
              "returned": _bounded(returned)}
    keys = [item["key"] for group in groups.values() for item in group["items"]]
    reminded = {}
    for reminder in Reminder.objects.filter(item_key__in=keys).select_related("recipient"):
        reminded.setdefault(reminder.item_key, []).append(
            {"manager": reminder.recipient.pk, "name": display(reminder.recipient),
             "read": bool(reminder.read_at)})
    for group in groups.values():
        for item in group["items"]:
            item["reminded"] = sorted(reminded.get(item["key"], []), key=lambda r: r["manager"])
    return groups


# ---------------------------------------------------------------- scheduled hours

def _minutes(start, end):
    return end.hour * 60 + end.minute - (start.hour * 60 + start.minute)


def hours_data(actor, start, end):
    buckets = {}
    for shift in (Shift.objects.filter(schedule__status="published",
                                       date__gte=start, date__lte=end)
                  .select_related("employee").order_by("date", "start", "id")):
        minutes = _minutes(shift.start, shift.end)
        bucket = buckets.setdefault(shift.employee_id, {"person": shift.employee, "minutes": 0, "shifts": []})
        bucket["minutes"] += minutes
        bucket["shifts"].append({"date": str(shift.date), "start": shift.start.strftime("%H:%M"),
                                 "end": shift.end.strftime("%H:%M"), "kind": shift.kind,
                                 "minutes": minutes})
    employees = []
    for person in Account.objects.filter(role="Employee", is_active=True).order_by("id"):
        bucket = buckets.pop(person.pk, None)
        employees.append({"id": person.pk, "name": display(person), "active": True,
                          "minutes": bucket["minutes"] if bucket else 0,
                          "shifts": bucket["shifts"] if bucket else []})
    for bucket in sorted(buckets.values(), key=lambda b: b["person"].pk):
        employees.append({"id": bucket["person"].pk, "name": display(bucket["person"]), "active": False,
                          "minutes": bucket["minutes"], "shifts": bucket["shifts"]})
    return {"basis": "published", "total_minutes": sum(e["minutes"] for e in employees),
            "employees": employees}


# ---------------------------------------------------------------- operations summary

# Human key actions singled out in the summary; system events (e.g. prescreen)
# count toward the total but are never itemized.
SUMMARY_ACTIONS = ("publish", "sidework_submit", "sidework_review", "reminder_send")


def operations_data(actor, start, end, todo, hours):
    """Deterministic read-only summary; totals come from full authorized queries.

    Page-level caps (100 per todo group, 50 audit rows) only limit what the lists
    display; every count below is computed over the whole range.
    """
    owner_actor(actor)
    low, high = _local_bounds(start, end)
    queryset = Audit.objects.filter(at__gte=low, at__lte=high)
    total = queryset.count()
    counts = {action: queryset.filter(action=action).count() for action in SUMMARY_ACTIONS}
    entries = [{"type": "todo", "key": key, "count": todo[key]["total"], "link": f"#todo-{key}"}
               for key in ("unassigned", "failed", "submitted", "returned")]
    entries.append({
        "type": "hours", "link": "#hours",
        "total_minutes": hours["total_minutes"],
        "employees": sum(1 for person in hours["employees"] if person["shifts"]),
        "shifts": sum(len(person["shifts"]) for person in hours["employees"]),
        "draft_excluded": True,
    })
    entries.append({"type": "audit", "link": "#audit-list", "total": total, "counts": counts})
    empty = (all(entry["count"] == 0 for entry in entries if entry["type"] == "todo")
             and hours["total_minutes"] == 0 and total == 0)
    return {"from": str(start), "to": str(end), "range_days": (end - start).days + 1,
            "time_zone": settings.TIME_ZONE, "source": "system",
            "empty": empty, "entries": entries}


# ---------------------------------------------------------------- summary

def summary_data(actor, raw_from, raw_to):
    owner_actor(actor)
    if raw_from is None and raw_to is None:
        # First page load: the current operating week, filled back into the inputs.
        start, end = default_range()
    elif raw_from is None or raw_to is None:
        raise Problem("invalid_range")
    else:
        start, end = range_values(raw_from, raw_to)
    todo = todo_data(actor, start, end)
    hours = hours_data(actor, start, end)
    return {
        "from": str(start), "to": str(end), "range_days": (end - start).days + 1,
        "time_zone": settings.TIME_ZONE, "week_start": settings.WEEK_START,
        "generated_at": clock.now().isoformat(),
        "todo": todo,
        "hours": hours,
        "operations": operations_data(actor, start, end, todo, hours),
        "managers": [{"id": m.pk, "name": display(m)}
                     for m in Account.objects.filter(role="Manager", is_active=True).order_by("id")],
    }


# ---------------------------------------------------------------- audit listing

def _local_bounds(start, end):
    zone = ZoneInfo(settings.TIME_ZONE)
    return (datetime.combine(start, time.min, tzinfo=zone),
            datetime.combine(end, time.max, tzinfo=zone))


def audit_data(actor, raw_from, raw_to, raw_actor, raw_action, raw_page):
    owner_actor(actor)
    start, end = audit_range(raw_from, raw_to)
    low, high = _local_bounds(start, end)
    queryset = Audit.objects.filter(at__gte=low, at__lte=high)
    if raw_actor not in (None, ""):
        person_id = positive_id(raw_actor, "invalid_actor")
        if not Account.objects.filter(pk=person_id).exists():
            raise Problem("invalid_actor")
        queryset = queryset.filter(actor_id=person_id)
    if raw_action not in (None, ""):
        if not isinstance(raw_action, str) or not re.fullmatch(r"[a-z0-9_]{1,32}", raw_action):
            raise Problem("invalid_action")
        queryset = queryset.filter(action=raw_action)
    page = 1
    if raw_page not in (None, ""):
        if not (isinstance(raw_page, str) and re.fullmatch(r"[1-9][0-9]{0,4}", raw_page)):
            raise Problem("invalid_page")
        page = int(raw_page)
    total = queryset.count()
    rows = list(queryset.select_related("actor").order_by("-at", "-id")[(page - 1) * PAGE_SIZE:page * PAGE_SIZE])
    names = _account_names([r.object for r in rows])
    people = []
    for item in (Audit.objects.filter(at__gte=low, at__lte=high, actor__isnull=False)
                 .values("actor_id").annotate(count=Count("id"), last=Max("at")).order_by("-count", "actor_id")):
        person = Account.objects.get(pk=item["actor_id"])
        people.append({"id": person.pk, "name": display(person), "role": person.role, "active": person.is_active,
                       "count": item["count"], "last": item["last"].isoformat()})
    return {
        "from": str(start), "to": str(end),
        "page": page, "page_size": PAGE_SIZE, "total": total,
        "pages": max(1, -(-total // PAGE_SIZE)),
        "entries": [{"id": r.pk, "at": r.at.isoformat(), "actor": display(r.actor) or "System", "actor_id": r.actor_id,
                     "role": r.role, "action": r.action, "object": r.object, "result": r.result,
                     "details": r.details, "summary": describe(r, names)} for r in rows],
        "people": people,
        "filters": {
            "actions": action_options(Audit.objects.values_list("action", flat=True).distinct()),
            "actors": [{"id": a.pk, "name": display(a), "role": a.role, "active": a.is_active}
                       for a in Account.objects.order_by("id")],
        },
    }


def _account_names(objects):
    ids = {int(o[8:]) for o in objects if o.startswith("account:") and o[8:].isdigit()}
    if not ids:
        return {}
    return {a.pk: display(a) for a in Account.objects.filter(pk__in=ids)}


# ---------------------------------------------------------------- reminders

def _reminder_item(payload):
    item_type = payload.get("item_type")
    if item_type == "assignment":
        assignment = Assignment.objects.select_related("employee").filter(
            pk=positive_id(payload.get("item_id"), "invalid_item")).first()
        if not assignment:
            raise Problem("invalid_item")
        name = display(assignment.employee) if assignment.employee_id else None
        return ("assignment", f"assignment:{assignment.pk}",
                f"{assignment.date} · {assignment.section_name} · {assignment.slot} · "
                f"{assignment.title} · {name or 'unassigned'}")
    if item_type == "day":
        day = date_value(payload.get("item_id"))
        run = AssignmentRun.objects.filter(date=day, status="failed").order_by("-updated_at").first()
        if not run:
            raise Problem("invalid_item")
        return ("day", f"day:{day}", f"{day} · assignment failed · {(run.error or '')[:80]}")
    raise Problem("invalid_item")


@transaction.atomic
def remind(actor, payload):
    owner_actor(actor)
    manager = Account.objects.filter(pk=positive_id(payload.get("manager_id"), "invalid_manager"),
                                     role="Manager", is_active=True).first()
    if not manager:
        raise Problem("invalid_manager")
    item_type, item_key, label = _reminder_item(payload)
    try:
        with transaction.atomic():
            reminder = Reminder.objects.create(sender=actor, recipient=manager, item_type=item_type,
                                                item_key=item_key, item_label=label[:200])
        result = "sent"
    except IntegrityError:
        # Double submissions and retries never create a duplicate reminder.
        reminder = Reminder.objects.get(recipient=manager, item_type=item_type, item_key=item_key)
        result = "already_exists"
    audit(actor, "reminder_send", f"reminder:{reminder.pk}",
          "sent" if result == "sent" else "duplicate",
          recipient=manager.pk, recipient_name=display(manager), item=item_key)
    return {"id": reminder.pk, "result": result,
            "manager": {"id": manager.pk, "name": display(manager)},
            "item_type": item_type, "item_key": item_key}


def reminder_link(item_type, item_key):
    _, _, raw = item_key.partition(":")
    if item_type == "assignment":
        return f"/reviews/?assignment={raw}"
    if item_type == "day":
        return f"/sidework/?date={raw}"
    return None


def reminders_data(actor):
    manager_actor(actor)
    rows = list(Reminder.objects.filter(recipient=actor)
                .select_related("sender")
                .order_by(F("read_at").asc(nulls_first=True), "-created_at")[:200])
    return {
        "unread": sum(1 for r in rows if r.read_at is None),
        "items": [{"id": r.pk, "item_type": r.item_type, "item_key": r.item_key, "label": r.item_label,
                   "sender": display(r.sender), "created_at": r.created_at.isoformat(),
                   "read_at": r.read_at.isoformat() if r.read_at else None,
                   "read_by": None, "link": reminder_link(r.item_type, r.item_key)} for r in rows],
    }


@transaction.atomic
def mark_read(actor, payload):
    manager_actor(actor)
    reminder = Reminder.objects.select_for_update().filter(
        pk=positive_id(payload.get("id")), recipient=actor).first()
    if not reminder:
        raise Problem("not_found", 404)
    if reminder.read_at is None:
        reminder.read_at = clock.now()
        reminder.read_by = actor
        reminder.save(update_fields=["read_at", "read_by"])
        audit(actor, "reminder_read", f"reminder:{reminder.pk}", "read",
              sender=reminder.sender_id, item=reminder.item_key)
        return {"id": reminder.pk, "result": "read"}
    return {"id": reminder.pk, "result": "already_read"}
