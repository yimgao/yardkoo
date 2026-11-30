"""Sidework photo pre-screen: a local, deterministic mock analyzer.

The pre-screen is advisory only. It never writes submissions, reviews, schedules,
assignments or reminders; its single write is the Prescreen row bound to one
submission version, plus a system audit row. Analyzer output is treated as
untrusted and validated before write-back: unknown kinds, photos from another
submission, overlong notes or malformed rows fail the task and leave manual
review untouched.
"""
from django.conf import settings
from django.db import transaction
from django.utils import timezone as clock

from .models import Audit, Photo, Prescreen, Submission
from . import sidework

KINDS = ("blurry", "area_missing", "dark", "unverifiable")
ENGINE = "mock-v1"
SOURCE = "mock"
MAX_FINDINGS = 20
MAX_NOTE = 200


class PrescreenError(Exception):
    """The analyzer output is unusable; the task fails and manual review continues."""


def enabled():
    return bool(getattr(settings, "PHOTO_PRESCREEN_ENABLED", False))


# ---------------------------------------------------------------- mock analyzer

def analyze(submission):
    """Deterministic mock: the same submission always yields the same findings.

    Inputs are limited to this submission's evidence photos, the task standard
    and the evidence requirement. No reference photos, credentials or unrelated
    employee data are read.
    """
    photos = list(Photo.objects.filter(submission=submission).order_by("id"))
    if not photos:
        return [{"kind": "unverifiable", "photo": None, "note": ""}]
    findings = []
    for photo in photos:
        name = (photo.name or "").lower()
        if "blur" in name:
            findings.append({"kind": "blurry", "photo": photo.pk, "note": ""})
        if "dark" in name:
            findings.append({"kind": "dark", "photo": photo.pk, "note": ""})
    assignment = submission.assignment
    standard = f"{assignment.standard} {assignment.evidence_requirement}".lower()
    if ("close-up" in standard or "特写" in standard) and \
            not any("close" in (p.name or "").lower() for p in photos):
        findings.append({"kind": "area_missing", "photo": photos[0].pk, "note": ""})
    return findings


# ---------------------------------------------------------------- output validation

def validate_findings(findings, submission):
    """Reject anything that could masquerade as business data or foreign photos."""
    if not isinstance(findings, list) or len(findings) > MAX_FINDINGS:
        raise PrescreenError("invalid_findings")
    own_photos = set(Photo.objects.filter(submission=submission).values_list("id", flat=True))
    clean = []
    for finding in findings:
        if not isinstance(finding, dict) or set(finding) - {"kind", "photo", "note"}:
            raise PrescreenError("invalid_fields")
        kind = finding.get("kind")
        if kind not in KINDS:
            raise PrescreenError("invalid_kind")
        photo = finding.get("photo")
        if photo is not None and photo not in own_photos:
            raise PrescreenError("foreign_photo")
        note = finding.get("note", "")
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            raise PrescreenError("invalid_note")
        clean.append({"kind": kind, "photo": photo, "note": note})
    return clean


# ---------------------------------------------------------------- processing

def _audit(submission, result, findings):
    Audit.objects.create(
        actor=None, role="System", action="prescreen", object=f"submission:{submission.pk}",
        result=result,
        details={"version": submission.version, "assignment": submission.assignment_id,
                 "employee": submission.employee_id, "engine": ENGINE, "source": SOURCE,
                 "kinds": [f["kind"] for f in findings],
                 "photos": Photo.objects.filter(submission=submission).count()})


def _fail(task, error):
    task.status = "failed"
    task.error = str(error)[:200]
    task.processed_at = clock.now()
    task.save()
    _audit(task.submission, "failed", [])
    return "failed"


def process_pending(limit=200):
    """Process pending pre-screen tasks; safe to run repeatedly.

    A completed or failed task is never reprocessed; a pending task survives
    process interruption and is picked up on the next run.
    """
    tasks = list(Prescreen.objects.filter(status="pending")
                 .select_related("submission", "submission__assignment").order_by("id")[:limit])
    summary = {"pending": len(tasks), "completed": 0, "failed": 0, "superseded": 0}
    for task in tasks:
        submission = task.submission
        try:
            findings = validate_findings(analyze(submission), submission)
        except PrescreenError as exc:
            summary[_fail(task, exc.args[0] if exc.args else "invalid_output")] += 1
            continue
        except Exception as exc:  # any analyzer crash only fails this task
            summary[_fail(task, exc)] += 1
            continue
        with transaction.atomic():
            task = Prescreen.objects.select_for_update().get(pk=task.pk)
            if task.status != "pending":
                continue  # another run just processed it; never duplicate results
            # Re-check the bound version is still the assignment's latest before
            # writing back; a newer submission supersedes this result.
            latest = sidework.latest_submission(submission.assignment)
            task.status = "completed" if latest.pk == submission.pk else "superseded"
            task.engine = ENGINE
            task.source = SOURCE
            task.findings = findings
            task.error = ""
            task.processed_at = clock.now()
            task.save()
            _audit(submission, task.status, findings)
        summary[task.status] += 1
    return summary
