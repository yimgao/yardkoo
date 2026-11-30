"""Sidework configuration, one-time assignment generation, submissions and manual review.

Assignment generation is additive and idempotent: it never overwrites an existing
assignment, a manager adjustment or an employee submission. Generation runs after
the publish transaction commits, so a generation failure can never invalidate an
already published schedule.
"""
import random
import re
import uuid
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from PIL import Image

from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Case, Prefetch, ProtectedError, When

from .models import (Account, Assignment, AssignmentRun, Audit, DaySections, Photo,
                     Prescreen, Review, Schedule, Shift, SideworkSection, Submission, TaskTemplate)
from .services import Problem, audit, version_value, week_value

SLOTS = ("opening", "midshift", "closing")
# Opening first, midshift second, closing last — not alphabetical.
SLOT_RANK = Case(When(slot="opening", then=0), When(slot="midshift", then=1), default=2)
MAX_PHOTO_BYTES = 8 * 1024 * 1024
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif"}
# Pillow format names accepted for decoded content checks.
IMAGE_FORMATS = {"PNG", "JPEG", "GIF", "WEBP"}


# ---------------------------------------------------------------- validation

def date_value(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise Problem("invalid_date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Problem("invalid_date")


def positive_id(value, code="invalid_id"):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value) and int(value) > 0:
        return int(value)
    raise Problem(code)


def text_value(value, maximum, code="invalid_text", allow_empty=True):
    if not isinstance(value, str) or len(value) > maximum:
        raise Problem(code)
    if not allow_empty and not value.strip():
        raise Problem(code)
    return value


def ids_value(value, code="invalid_ids"):
    if not isinstance(value, list) or len(value) > 200:
        raise Problem(code)
    return [positive_id(v, code) for v in value]


def read_actor(actor):
    if not actor.is_active or actor.role not in ("Manager", "Owner"):
        raise Problem("forbidden", 403)
    return actor


def manager_actor(actor):
    # Managers and Owners both configure sidework, generate, reassign and review.
    if not actor.is_active or actor.role not in ("Manager", "Owner"):
        raise Problem("forbidden", 403)
    return actor


def employee_actor(actor):
    if not actor.is_active or actor.role != "Employee":
        raise Problem("forbidden", 403)
    return actor


def active_employee(employee_id):
    person = Account.objects.filter(pk=employee_id, role="Employee", is_active=True).first()
    if not person:
        raise Problem("invalid_employee")
    return person


# ---------------------------------------------------------------- serializers

def photo_data(photo):
    return {"id": photo.pk, "name": photo.name,
            "url": f"/api/sidework/photo/{photo.pk}", "kind": photo.kind}


def reference_photos(ids, found=None):
    if not ids:
        return []
    if found is None:
        found = {p.pk: p for p in Photo.objects.filter(pk__in=ids, kind="reference")}
    return [photo_data(found[i]) for i in ids if i in found]


def review_data(review):
    if not review:
        return None
    return {"decision": review.decision, "reason": review.reason,
            "reviewer": review.reviewer.get_full_name() or review.reviewer.username,
            "at": review.created_at.isoformat()}


def _reference_map(assignments_or_tasks):
    ids = set()
    for row in assignments_or_tasks:
        ids.update(row.reference_photo_ids or [])
    if not ids:
        return {}
    return {p.pk: p for p in Photo.objects.filter(pk__in=ids, kind="reference")}


def _items_and_status(assignment, submissions, reviews, photos_by_sub, history=True):
    """Assemble one assignment's submissions and status from preloaded maps."""
    items = []
    for sub in submissions:
        items.append({"id": sub.pk, "version": sub.version, "note": sub.note,
                      "employee": sub.employee_id, "at": sub.created_at.isoformat(),
                      "photos": [photo_data(p) for p in photos_by_sub.get(sub.pk, [])],
                      "review": review_data(reviews.get(sub.pk))})
    latest = submissions[-1] if submissions else None
    if assignment.employee_id is None:
        status = "unassigned"
    elif latest is None:
        status = "assigned"
    elif latest.pk not in reviews:
        status = "submitted"
    else:
        status = reviews[latest.pk].decision
    return items if history else items[-1:], status, items[-1] if items else None


def assignment_data(assignment, history=True):
    submissions = list(assignment.submissions.order_by("version"))
    reviews = {r.submission_id: r for r in Review.objects.filter(submission__in=submissions).select_related("reviewer")}
    photos_by_sub = {sub.pk: list(Photo.objects.filter(submission=sub).order_by("id"))
                     for sub in submissions}
    return _assignment_payload(assignment, submissions, reviews, photos_by_sub,
                               _reference_map([assignment]), assignment.employee, history)


def serialize_assignments(assignments, history=True):
    """Batch serializer: a constant number of queries regardless of row count.

    Loads submissions, reviews, photos, reference images and employees once,
    then assembles every assignment from in-memory maps.
    """
    assignments = list(assignments)
    if not assignments:
        return []
    submissions = list(Submission.objects.filter(assignment_id__in=[a.pk for a in assignments]).order_by("version"))
    by_assignment = {}
    for sub in submissions:
        by_assignment.setdefault(sub.assignment_id, []).append(sub)
    reviews = {r.submission_id: r for r in
               Review.objects.filter(submission_id__in=[s.pk for s in submissions]).select_related("reviewer")}
    photos_by_sub = {}
    for photo in Photo.objects.filter(submission_id__in=[s.pk for s in submissions]).order_by("id"):
        photos_by_sub.setdefault(photo.submission_id, []).append(photo)
    employees = {e.pk: e for e in Account.objects.filter(
        pk__in=[a.employee_id for a in assignments if a.employee_id])}
    refs = _reference_map(assignments)
    return [_assignment_payload(a, by_assignment.get(a.pk, []), reviews, photos_by_sub,
                                refs, employees.get(a.employee_id), history)
            for a in assignments]


def _assignment_payload(assignment, submissions, reviews, photos_by_sub, refs, employee, history=True):
    items, status, latest_item = _items_and_status(assignment, submissions, reviews, photos_by_sub, history)
    return {
        "id": assignment.pk, "date": str(assignment.date), "section_id": assignment.section_id,
        "section": assignment.section_name, "slot": assignment.slot, "title": assignment.title,
        "standard": assignment.standard, "evidence_requirement": assignment.evidence_requirement, "photo_policy": assignment.photo_policy,
        "reference_photos": reference_photos(assignment.reference_photo_ids, found=refs),
        "employee": assignment.employee_id,
        "employee_name": employee.get_full_name() or employee.username if employee else None,
        "origin": assignment.origin, "version": assignment.version, "status": status,
        "submissions": items,
        "latest": latest_item,
    }


def templates_data(actor):
    read_actor(actor)
    result = []
    sections = list(SideworkSection.objects.order_by("id").prefetch_related(
        Prefetch("templates", queryset=TaskTemplate.objects.order_by("id"))))
    refs = _reference_map([task for section in sections for task in section.templates.all()])
    for section in sections:
        tasks = []
        for task in section.templates.all():
            tasks.append({"id": task.pk, "slot": task.slot, "title": task.title,
                          "standard": task.standard, "evidence_requirement": task.evidence_requirement, "photo_policy": task.photo_policy,
                          "reference_photos": reference_photos(task.reference_photo_ids, found=refs),
                          "active": task.active, "version": task.version})
        result.append({"id": section.pk, "name": section.name, "active": section.active,
                       "version": section.version, "tasks": tasks})
    return {"sections": result}


def day_data(actor, raw_date):
    read_actor(actor)
    day = date_value(raw_date)
    enabled = DaySections.objects.filter(date=day).first()
    enabled_ids = list(enabled.sections.values_list("id", flat=True)) if enabled else []
    week = day - timedelta(days=(day.weekday() - settings.WEEK_START) % 7)
    schedule = Schedule.objects.filter(week=week, status="published").first()
    run = None
    if schedule:
        run = AssignmentRun.objects.select_related("actor").filter(date=day, schedule=schedule,
                                           schedule_version=schedule.version).first()
    assignments = Assignment.objects.filter(date=day).select_related("employee", "section").order_by("section__name", SLOT_RANK, "id")
    return {
        "date": str(day), "week": str(week),
        "sections": [{"id": s.pk, "name": s.name, "active": s.active} for s in SideworkSection.objects.order_by("id")],
        "enabled": enabled_ids, "day_version": enabled.version if enabled else 0,
        "schedule": {"status": schedule.status, "version": schedule.version,
                     "published_at": schedule.published_at.isoformat() if schedule and schedule.published_at else None} if schedule else None,
        "run": {"status": run.status, "error": run.error, "counts": run.counts,
                "actor": run.actor.get_full_name() if run and run.actor else None,
                "at": run.updated_at.isoformat()} if run else None,
        "needs_assignment": bool(schedule and enabled_ids and (run is None or run.status != "completed")),
        "assignments": serialize_assignments(assignments),
        "employees": [{"id": e.pk, "name": e.get_full_name() or e.username}
                      for e in Account.objects.filter(role="Employee", is_active=True).order_by("id")],
    }


def worked_dates(employee):
    """Published-shift dates for one employee; checklists only show on these days."""
    return set(Shift.objects.filter(employee=employee, schedule__status="published")
               .values_list("date", flat=True))


def mine_data(actor, raw_date=None):
    employee_actor(actor)
    # An employee sees a checklist only for days they actually work:
    # a published shift that day AND the task assigned to them.
    queryset = (Assignment.objects.filter(employee=actor, date__in=worked_dates(actor))
                .select_related("employee", "section"))
    if raw_date is not None:
        queryset = queryset.filter(date=date_value(raw_date))
    rows = list(queryset.order_by("-date", SLOT_RANK, "id")[:300])
    return {"date": raw_date, "assignments": serialize_assignments(rows, history=False)}


def prescreen_payload(latest, task):
    """Serialize the pre-screen bound to one submission; managers only."""
    if latest is None:
        return None
    if not getattr(settings, "PHOTO_PRESCREEN_ENABLED", False):
        return {"status": "off", "engine": "", "at": None, "findings": []}
    if task is None:
        return {"status": "missing", "engine": "", "at": None, "findings": []}
    findings = [{"kind": finding.get("kind"), "note": finding.get("note", ""),
                 "photo": finding.get("photo"),
                 "photo_url": f"/api/sidework/photo/{finding['photo']}" if finding.get("photo") else None}
                for finding in (task.findings or [])]
    return {"status": task.status, "engine": task.engine,
            "at": task.processed_at.isoformat() if task.processed_at else None,
            "findings": findings}


def reviews_data(actor):
    read_actor(actor)
    ids = list(Assignment.objects.filter(submissions__isnull=False).values_list("id", flat=True).distinct())
    rows = Assignment.objects.filter(pk__in=ids).select_related("employee", "section")
    data = serialize_assignments(rows)
    if actor.role == "Manager":
        # Pre-screen hints are manager-only; employees and owners never receive them.
        latest_ids = [item["latest"]["id"] for item in data if item["latest"]]
        tasks = {task.submission_id: task for task in Prescreen.objects.filter(submission_id__in=latest_ids)}
        for item in data:
            if item["latest"]:
                item["latest"]["prescreen"] = prescreen_payload(item["latest"], tasks.get(item["latest"]["id"]))
    data.sort(key=lambda item: (item["latest"]["at"] if item["latest"] else "", item["id"]), reverse=True)
    return {"items": data}


# ---------------------------------------------------------------- config writes

@transaction.atomic
def save_section(actor, payload):
    manager_actor(actor)
    action = payload.get("action")
    if action == "create":
        name = text_value(payload.get("name"), 80, allow_empty=False)
        section = SideworkSection.objects.create(name=name)
        result = "created"
    elif action in ("update", "deactivate", "delete"):
        section = SideworkSection.objects.select_for_update().filter(pk=positive_id(payload.get("id"))).first()
        if not section:
            raise Problem("invalid_id")
        if version_value(payload.get("version")) != section.version:
            raise Problem("stale_version", 409)
        if action == "delete":
            return _delete_row(actor, "sidework_section_save", f"section:{section.pk}", section)
        if action == "update":
            section.name = text_value(payload.get("name"), 80, allow_empty=False)
            section.version += 1
            section.save()
            result = "updated"
        else:
            section.active = False
            section.version += 1
            section.save()
            # Disabling also removes templates from future day generation.
            TaskTemplate.objects.filter(section=section, active=True).update(active=False, version=0)
            result = "deactivated"
    else:
        raise Problem("invalid_action")
    audit(actor, "sidework_section_save", f"section:{section.pk}", result,
          version=section.version, name=section.name, active=section.active)
    return {"id": section.pk, "name": section.name, "active": section.active, "version": section.version}


def _delete_row(actor, action, object_ref, row, **details):
    """Hard delete only rows with no history; referenced rows stay deactivated."""
    pk = row.pk
    try:
        with transaction.atomic():
            row.delete()
    except ProtectedError:
        raise Problem("has_history", 409)
    audit(actor, action, object_ref, "deleted", **details)
    return {"id": pk, "deleted": True}


def _validated_reference_ids(actor, value, template=None):
    ids = ids_value(value)
    if len(ids) > 6:
        raise Problem("invalid_ids")
    photos = Photo.objects.filter(pk__in=ids, kind="reference")
    if photos.count() != len(set(ids)):
        raise Problem("invalid_photo")
    for photo in photos:
        if photo.uploader_id != actor.pk:
            raise Problem("invalid_photo")
        if photo.template_id not in (None, template.pk if template else None):
            raise Problem("invalid_photo")
    return ids


@transaction.atomic
def save_task(actor, payload):
    manager_actor(actor)
    action = payload.get("action")
    if action == "create":
        section = SideworkSection.objects.filter(pk=positive_id(payload.get("section_id")), active=True).first()
        if not section:
            raise Problem("invalid_section")
        task = TaskTemplate(section=section, active=True, version=0)
    elif action in ("update", "deactivate", "delete"):
        task = TaskTemplate.objects.select_for_update().select_related("section").filter(pk=positive_id(payload.get("id"))).first()
        if not task:
            raise Problem("invalid_id")
        if version_value(payload.get("version")) != task.version:
            raise Problem("stale_version", 409)
        if action == "delete":
            return _delete_row(actor, "sidework_task_save", f"task:{task.pk}", task,
                               section_id=task.section_id, slot=task.slot)
    else:
        raise Problem("invalid_action")
    if action != "deactivate":
        slot = payload.get("slot")
        if slot not in SLOTS:
            raise Problem("invalid_slot")
        if slot == "midshift" and not task.section.active:
            raise Problem("invalid_section")
        task.slot = slot
        task.title = text_value(payload.get("title"), 120, allow_empty=False)
        task.standard = text_value(payload.get("standard", ""), 4000)
        task.evidence_requirement = text_value(payload.get("evidence_requirement", ""), 2000)
        task.photo_policy = photo_policy_value(payload.get("photo_policy", "optional"))
        task.reference_photo_ids = _validated_reference_ids(actor, payload.get("reference_photo_ids", []),
                                                            task if task.pk else None)
    if action == "deactivate":
        task.active = False
        result = "deactivated"
    elif action == "create":
        result = "created"
    else:
        result = "updated"
    task.version = (task.version or 0) + 1
    task.save()
    for photo in Photo.objects.filter(pk__in=task.reference_photo_ids, kind="reference"):
        if photo.template_id is None:
            photo.template = task
            photo.save(update_fields=["template"])
    audit(actor, "sidework_task_save", f"task:{task.pk}", result,
          section_id=task.section_id, slot=task.slot, version=task.version, active=task.active)
    return {"id": task.pk, "section_id": task.section_id, "slot": task.slot,
            "title": task.title, "active": task.active, "version": task.version}


@transaction.atomic
def save_day_sections(actor, payload):
    manager_actor(actor)
    day = date_value(payload.get("date"))
    version = version_value(payload.get("version"))
    source = payload.get("copy_from")
    if source is not None:
        # Copy another day's enabled sections so managers need not re-tick boxes.
        source_day = date_value(source)
        source_record = DaySections.objects.filter(date=source_day).first()
        if not source_record:
            raise Problem("source_not_configured", 404)
        section_ids = list(source_record.sections.filter(active=True).values_list("id", flat=True))
    else:
        section_ids = ids_value(payload.get("sections"))
        valid = set(SideworkSection.objects.filter(active=True).values_list("id", flat=True))
        if any(i not in valid for i in section_ids):
            raise Problem("invalid_section")
    record = DaySections.objects.select_for_update().filter(date=day).first()
    if version != (record.version if record else 0):
        raise Problem("stale_version", 409)
    before = list(record.sections.values_list("id", flat=True)) if record else []
    if record is None:
        record = DaySections(date=day, version=0, updated_by=actor)
        record.save()
    record.version += 1
    record.updated_by = actor
    record.save()
    record.sections.set(section_ids)
    after = list(record.sections.values_list("id", flat=True))
    audit(actor, "sidework_day_sections", f"day:{day}", "copied" if source is not None else "saved",
          version=record.version, before=before, after=after,
          **({"source": str(source_day)} if source is not None else {}))
    return {"date": str(day), "sections": after, "version": record.version}


# ---------------------------------------------------------------- plan / generation

def _minutes(value):
    return value.hour * 60 + value.minute


# Stable slot windows (development store-hours assumption), independent of whichever
# shifts happen to be published. A shift is a candidate only when it actually
# overlaps the window, so a short early shift leaves Closing pending rather than
# covering every slot. Override SIDEWORK_SLOT_WINDOWS in settings for real hours.
SLOT_WINDOWS = getattr(settings, "SIDEWORK_SLOT_WINDOWS", {
    "opening": (8 * 60, 12 * 60), "midshift": (12 * 60, 17 * 60),
    "closing": (17 * 60, 23 * 60)})


def _pick(candidates, used):
    shuffled = list(candidates)
    random.shuffle(shuffled)
    return min(shuffled, key=lambda employee: used.get(employee, 0))


def build_plan(templates, shifts):
    """Return one (template, employee-or-None) decision per enabled template.

    A section whose every slot is covered by the same employee is assigned as a
    whole (balanced across candidates); otherwise each slot is filled from the
    employees on duty at that slot's anchor. Missing coverage stays unassigned.
    """
    eligible = {}
    for slot in SLOTS:
        start, end = SLOT_WINDOWS[slot]
        eligible[slot] = sorted({s["employee_id"] for s in shifts
                                 if _minutes(s["start"]) < end and _minutes(s["end"]) > start})
    by_section = {}
    for task in templates:
        by_section.setdefault(task.section_id, []).append(task)
    used, plan = {}, []
    full_sections, split_sections = [], []
    for section_id, tasks in by_section.items():
        slots = {t.slot for t in tasks}
        candidates = set.intersection(*[set(eligible.get(slot, [])) for slot in slots]) if slots else set()
        (full_sections if candidates else split_sections).append((section_id, tasks, candidates))
    # Fewest eligible people first keeps scarce full-day staff for scarce sections.
    full_sections.sort(key=lambda item: (len(item[2]), item[0]))
    for _, tasks, candidates in full_sections:
        chosen = _pick(candidates, used)
        used[chosen] = used.get(chosen, 0) + 1
        for task in tasks:
            plan.append({"template": task, "employee_id": chosen})
    for _, tasks, _ in split_sections:
        for task in tasks:
            candidates = eligible.get(task.slot, [])
            if not candidates:
                plan.append({"template": task, "employee_id": None})
                continue
            chosen = _pick(candidates, used)
            used[chosen] = used.get(chosen, 0) + 1
            plan.append({"template": task, "employee_id": chosen})
    return plan


def enabled_section_ids(day):
    record = DaySections.objects.filter(date=day).first()
    if not record:
        return []
    return list(record.sections.filter(active=True).values_list("id", flat=True))


@transaction.atomic
def _generate_atomic(actor, day, schedule):
    run, _ = AssignmentRun.objects.get_or_create(
        date=day, schedule=schedule, schedule_version=schedule.version,
        defaults={"status": "failed", "actor": actor})
    run = AssignmentRun.objects.select_for_update().get(pk=run.pk)
    section_ids = enabled_section_ids(day)
    templates = list(TaskTemplate.objects.filter(section_id__in=section_ids, active=True)
                     .select_related("section").order_by("section__name", "id"))
    shifts = list(Shift.objects.filter(schedule=schedule, date=day)
                  .values("employee_id", "start", "end"))
    plan = build_plan(templates, shifts)
    created = reused = unassigned = 0
    for item in plan:
        task = item["template"]
        _, was_created = Assignment.objects.get_or_create(
            date=day, template=task,
            defaults={
                "section": task.section, "section_name": task.section.name, "slot": task.slot,
                "title": task.title, "standard": task.standard,
                "evidence_requirement": task.evidence_requirement, "photo_policy": task.photo_policy,
                "reference_photo_ids": list(task.reference_photo_ids),
                "employee_id": item["employee_id"], "origin": "auto",
                "source_schedule": schedule, "source_version": schedule.version,
            })
        if was_created:
            created += 1
        else:
            reused += 1
        if item["employee_id"] is None:
            unassigned += 1
    counts = {"created": created, "reused": reused, "unassigned": unassigned, "total": len(plan)}
    run.status = "completed"
    run.counts = counts
    run.error = ""
    run.actor = actor
    run.save()
    audit(actor, "sidework_assign", f"day:{day}", "generated" if created else "unchanged",
          version=schedule.version, **counts)
    return {"status": "completed", **counts}


@transaction.atomic
def _record_failure(actor, day, schedule, error):
    run, _ = AssignmentRun.objects.get_or_create(
        date=day, schedule=schedule, schedule_version=schedule.version,
        defaults={"status": "failed"})
    run.status = "failed"
    run.error = str(error)[:200]
    run.actor = actor
    run.save()
    audit(actor, "sidework_assign", f"day:{day}", "failed",
          version=schedule.version, error=run.error)


def generate_for_date(actor, day, schedule):
    if not enabled_section_ids(day):
        return {"status": "skipped"}
    try:
        return _generate_atomic(actor, day, schedule)
    except Exception as exc:  # a generation failure must never roll back publication
        _record_failure(actor, day, schedule, exc)
        return {"status": "failed", "error": str(exc)[:200]}


def after_publish(actor, schedule):
    """Called by services.publish after the publish transaction has committed."""
    days = list(Shift.objects.filter(schedule=schedule).values_list("date", flat=True).distinct())
    return {str(day): generate_for_date(actor, day, schedule) for day in days}


@transaction.atomic
def generate_now(actor, raw_date):
    manager_actor(actor)
    day = date_value(raw_date)
    week = day - timedelta(days=(day.weekday() - settings.WEEK_START) % 7)
    schedule = Schedule.objects.filter(week=week, status="published").first()
    if not schedule:
        raise Problem("no_published_schedule", 409)
    return {"date": str(day), **generate_for_date(actor, day, schedule)}


# ---------------------------------------------------------------- photos

def upload_photo(actor, uploaded, kind):
    if not actor.is_active or actor.role not in ("Employee", "Manager"):
        raise Problem("forbidden", 403)
    if kind not in ("reference", "evidence") or (actor.role == "Employee" and kind != "evidence"):
        raise Problem("invalid_photo")
    if uploaded is None or not getattr(uploaded, "name", None):
        raise Problem("invalid_photo")
    extension = Path(uploaded.name).suffix.lower().lstrip(".")
    if extension not in IMAGE_EXTENSIONS or not (uploaded.content_type or "").startswith("image/"):
        raise Problem("invalid_photo")
    if uploaded.size > MAX_PHOTO_BYTES:
        raise Problem("photo_too_large")
    # A real, decodable image is required: matching extension and MIME are not
    # enough, and files that only carry an image signature are rejected here.
    try:
        with Image.open(uploaded) as probe:
            if probe.format not in IMAGE_FORMATS:
                raise Problem("invalid_photo")
            probe.verify()
    except Problem:
        raise
    except Exception:
        raise Problem("invalid_photo")
    finally:
        uploaded.seek(0)
    path = f"sidework/{kind}/{uuid.uuid4().hex}.{extension}"
    stored = default_storage.save(path, uploaded)
    photo = Photo.objects.create(file=stored, kind=kind, content_type=uploaded.content_type,
                                 name=uploaded.name[:180], size=uploaded.size, uploader=actor)
    audit(actor, "sidework_photo_upload", f"photo:{photo.pk}", "uploaded",
          kind=kind, size=uploaded.size)
    return photo_data(photo)


def can_read_photo(actor, photo):
    if not actor.is_active:
        return False
    if actor.role in ("Manager", "Owner"):
        return True
    if actor.role != "Employee":
        return False
    if photo.uploader_id == actor.pk:
        return True
    if photo.kind == "evidence" and photo.submission_id and photo.submission.employee_id == actor.pk:
        return True
    if photo.kind == "reference" and photo.template_id and Assignment.objects.filter(
            employee=actor, template=photo.template).exists():
        return True
    return False


def photo_for(actor, photo_id):
    photo = Photo.objects.filter(pk=positive_id(photo_id)).select_related("submission", "template").first()
    if not photo or not can_read_photo(actor, photo):
        raise Problem("not_found", 404)
    return photo


# ---------------------------------------------------------------- submit / review / reassign

def latest_submission(assignment):
    return assignment.submissions.order_by("-version").first()


PHOTO_POLICIES = ("optional", "required")


def photo_policy_value(value):
    if value not in PHOTO_POLICIES:
        raise Problem("invalid_photo_policy")
    return value


def _attached_photos(actor, value):
    ids = ids_value(value)
    if len(ids) > 8:
        raise Problem("invalid_photo")
    photos = list(Photo.objects.filter(pk__in=ids, kind="evidence"))
    if len(photos) != len(set(ids)) or any(p.uploader_id != actor.pk or p.submission_id for p in photos):
        raise Problem("invalid_photo")
    return photos


@transaction.atomic
def submit(actor, payload):
    employee_actor(actor)
    assignment_id = positive_id(payload.get("assignment_id"))
    expected = version_value(payload.get("version"))
    assignment = Assignment.objects.select_for_update().filter(pk=assignment_id, employee=actor).first()
    if not assignment:
        raise Problem("not_found", 404)
    latest = latest_submission(assignment)
    current = latest.version if latest else 0
    if expected != current:
        raise Problem("stale_submission", 409)
    if latest is not None and Review.objects.filter(submission=latest, decision="approved").exists():
        raise Problem("approved_locked", 409)
    note = text_value(payload.get("note", ""), 2000)
    photos = _attached_photos(actor, payload.get("photo_ids", []))
    if assignment.photo_policy == "required" and not photos:
        raise Problem("photo_required")
    version = current + 1
    submission = Submission.objects.create(assignment=assignment, version=version,
                                           employee=actor, note=note)
    for photo in photos:
        photo.submission = submission
        photo.save(update_fields=["submission"])
    # Register the pre-screen task in the same transaction; it never blocks the
    # submission and is skipped entirely when the feature is disabled.
    if getattr(settings, "PHOTO_PRESCREEN_ENABLED", False):
        Prescreen.objects.get_or_create(submission=submission)
    action = "sidework_submit" if version == 1 else "sidework_redo"
    audit(actor, action, f"assignment:{assignment.pk}", "submitted" if version == 1 else "redone",
          submission_id=submission.pk, version=version, photos=[p.pk for p in photos], note=note)
    return assignment_data(assignment)


@transaction.atomic
def review(actor, payload):
    manager_actor(actor)
    submission = Submission.objects.select_for_update().select_related("assignment").filter(
        pk=positive_id(payload.get("submission_id"))).first()
    if not submission:
        raise Problem("not_found", 404)
    decision = payload.get("decision")
    if decision not in ("approved", "returned"):
        raise Problem("invalid_decision")
    reason = text_value(payload.get("reason", ""), 2000)
    if decision == "returned" and not reason.strip():
        raise Problem("reason_required")
    if version_value(payload.get("version")) != submission.version:
        raise Problem("stale_submission", 409)
    latest = latest_submission(submission.assignment)
    if latest.pk != submission.pk or Review.objects.filter(submission=submission).exists():
        raise Problem("stale_submission", 409)
    Review.objects.create(submission=submission, decision=decision,
                          reason=reason if decision == "returned" else "", reviewer=actor)
    audit(actor, "sidework_review", f"assignment:{submission.assignment_id}", decision,
          submission_id=submission.pk, version=submission.version, reason=reason)
    return assignment_data(submission.assignment)


@transaction.atomic
def reassign(actor, payload):
    manager_actor(actor)
    assignment = Assignment.objects.select_for_update().select_related("employee", "section").filter(
        pk=positive_id(payload.get("assignment_id"))).first()
    if not assignment:
        raise Problem("not_found", 404)
    if version_value(payload.get("version")) != assignment.version:
        raise Problem("stale_version", 409)
    if latest_submission(assignment) is not None:
        raise Problem("submitted_locked", 409)
    employee = active_employee(positive_id(payload.get("employee_id"), "invalid_employee"))
    before = assignment.employee_id
    assignment.employee = employee
    assignment.origin = "manual"
    assignment.version += 1
    assignment.save()
    action = "manual_assign" if before is None else "reassign"
    audit(actor, action, f"assignment:{assignment.pk}", "assigned",
          before=before, after=employee.pk, version=assignment.version)
    return assignment_data(assignment)
