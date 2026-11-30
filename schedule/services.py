import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from django.conf import settings
from django.db import transaction
from django.utils import timezone as clock
from .models import Account, Schedule, Shift, Audit

class Problem(Exception):
    def __init__(self, code, status=400): self.code, self.status = code, status

def week_value(value):
    try:
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value): raise ValueError()
        d = date.fromisoformat(value)
        if d.weekday() != settings.WEEK_START: raise ValueError()
        return d
    except (ValueError, TypeError): raise Problem("invalid_week")

def version_value(value):
    if type(value) is not int or value < 0: raise Problem("invalid_version")
    return value

def validate_rows(rows, week):
    if not isinstance(rows, list) or len(rows) > 500: raise Problem("invalid_rows")
    clean, seen = [], set()
    zone = ZoneInfo(settings.TIME_ZONE)
    # One query for the whole batch instead of one employee lookup per row.
    active_ids = set(Account.objects.filter(role="Employee", is_active=True).values_list("id", flat=True)) if rows else set()
    for row in rows:
        if not isinstance(row, dict): raise Problem("invalid_rows")
        employee = row.get("employee")
        if type(employee) is not int or employee not in active_ids: raise Problem("invalid_employee")
        try:
            raw = row.get("date")
            if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",raw): raise ValueError()
            d = date.fromisoformat(raw)
            if not week <= d < week + timedelta(days=7): raise ValueError()
        except (TypeError, ValueError): raise Problem("invalid_date")
        start, end = row.get("start"), row.get("end")
        if not all(isinstance(t,str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",t) for t in (start,end)): raise Problem("invalid_time")
        if end <= start: raise Problem("invalid_time")
        # Do not silently choose an offset for an ambiguous/nonexistent wall time.
        for t in (start,end):
            dt = datetime.fromisoformat(f"{d}T{t}")
            a, b = dt.replace(tzinfo=zone, fold=0), dt.replace(tzinfo=zone, fold=1)
            if a.utcoffset() != b.utcoffset() or a.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != dt: raise Problem("ambiguous_time")
        if (employee,d) in seen: raise Problem("multiple_segments_pending")
        seen.add((employee,d))
        if row.get("kind") not in ("early", "late", "full", "custom"): raise Problem("invalid_kind")
        clean.append(dict(employee=employee,date=d.isoformat(),start=start,end=end,kind=row["kind"]))
    return clean

def audit(actor, action, week, result, **details):
    Audit.objects.create(actor=actor,role=actor.role,action=action,object=str(week),result=result,details=details)

def serialize(s, week):
    return {"week":str(week), "version":s.version if s else 0, "status":s.status if s else "empty", "rows":s.rows if s else [], "published_by":s.published_by.get_full_name() if s and s.published_by else None, "published_at":s.published_at.isoformat() if s and s.published_at else None}

@transaction.atomic
def save(actor, payload):
    week = week_value(payload.get("week")); version = version_value(payload.get("version"))
    # Row-level lock: a no-op on SQLite (IMMEDIATE transactions) but real on PostgreSQL.
    s = Schedule.objects.select_for_update().filter(week=week).first()
    if version != (s.version if s else 0): raise Problem("stale_version",409)
    if s and s.status == "published": raise Problem("published_locked",409)
    rows = validate_rows(payload.get("rows"),week)
    previous = s.rows if s else []
    if not s: s = Schedule(week=week,version=0)
    s.version += 1; s.rows = rows; s.save()
    audit(actor,"save_draft",week,"saved",version=s.version,before=previous,after=rows)
    return serialize(s,week)

def checked(payload):
    week = week_value(payload.get("week")); version = version_value(payload.get("version"))
    s = Schedule.objects.filter(week=week).first()
    if not s or s.version != version: raise Problem("stale_version",409)
    if s.status == "published": raise Problem("published_locked",409)
    rows = validate_rows(s.rows,week)
    if not rows: raise Problem("empty_draft")
    return s

@transaction.atomic
def publish_committed(actor, payload):
    # Catch domain failures inside the transaction so failed attempts are logged.
    try:
        week = week_value(payload.get("week")); version = version_value(payload.get("version"))
        s = Schedule.objects.select_for_update().filter(week=week).first()
        if not s or s.version != version: raise Problem("stale_version",409)
        if payload.get("confirmed") is not True: raise Problem("confirmation_required")
        if s.status == "published": return {**serialize(s,week),"result":"already_published"}
        s = checked(payload)
    except Problem as exc:
        audit(actor,"publish",str(payload.get("week",""))[:80],exc.code,version=payload.get("version"))
        return {"error":exc.code}, exc.status
    Shift.objects.bulk_create([Shift(schedule=s,version=s.version,ordinal=i,employee_id=r["employee"],date=r["date"],kind=r["kind"],start=r["start"],end=r["end"]) for i,r in enumerate(s.rows)])
    s.status="published"; s.published_by=actor; s.published_at=clock.now(); s.save()
    audit(actor,"publish",week,"published",version=s.version,count=len(s.rows),before="draft",after="published")
    return {**serialize(s,week),"result":"published"}


def publish(actor, payload):
    """Publish first; sidework generation happens after commit and never fails it."""
    result = publish_committed(actor, payload)
    if isinstance(result, tuple) or result.get("result") not in ("published", "already_published"):
        return result
    schedule = Schedule.objects.filter(week=result["week"]).first()
    if schedule and schedule.status == "published":
        from . import sidework  # local import avoids a module cycle
        try:
            sidework.after_publish(actor, schedule)
        except Exception:
            # sidework records its own failures; a published schedule stays valid.
            pass
    return result
