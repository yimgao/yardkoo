from django.db import models
from django.contrib.auth.models import AbstractUser

class Account(AbstractUser):
    role = models.CharField(max_length=12, choices=[(r,r) for r in ("Owner", "Manager", "Employee")], default="Employee")
    language = models.CharField(max_length=2, default="en", choices=[("en", "English"), ("zh", "Chinese")])
    # Opened-checklists watermark: newer assignments on worked days show a badge.
    checklists_seen_at = models.DateTimeField(null=True, blank=True)

class Schedule(models.Model):
    week = models.DateField(unique=True)
    version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=12, default="draft")
    rows = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)
    published_by = models.ForeignKey(Account, null=True, on_delete=models.PROTECT)
    published_at = models.DateTimeField(null=True)

class Shift(models.Model):
    schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    ordinal = models.PositiveIntegerField()
    employee = models.ForeignKey(Account, on_delete=models.PROTECT)
    date = models.DateField()
    kind = models.CharField(max_length=12)
    start = models.TimeField()
    end = models.TimeField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["schedule", "version", "ordinal"], name="unique_published_row")]
        # Overview hours and the employee shifts API filter on these columns.
        indexes = [models.Index(fields=["date"]),
                   models.Index(fields=["employee", "date"])]

class Availability(models.Model):
    employee = models.ForeignKey(Account, on_delete=models.PROTECT)
    week = models.DateField()
    version = models.PositiveIntegerField(default=1)
    rows = models.JSONField(default=list)
    # One submission per week: after the first save the week is locked and only a
    # manager/owner reset (2026-11-30 policy) unlocks it for editing again.
    locked = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["employee", "week"], name="unique_employee_availability_week")]


class ShiftTypeTime(models.Model):
    """Concrete wall-clock times for early/late/full, shared by availability and scheduling."""
    kind = models.CharField(max_length=10, choices=[(k, k) for k in ("early", "late", "full")], unique=True)
    start = models.TimeField()
    end = models.TimeField()
    # Optional Friday/Saturday times for the same kind (e.g. Double 12:00-23:00).
    fri_sat_start = models.TimeField(null=True, blank=True)
    fri_sat_end = models.TimeField(null=True, blank=True)
    # Demo seeds are clearly labelled; any manager/owner edit turns this off.
    is_demo = models.BooleanField(default=False)
    updated_by = models.ForeignKey(Account, null=True, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)


class ShiftTemplate(models.Model):
    """A named custom shift managers can reuse (early/late/full come from ShiftTypeTime)."""
    name = models.CharField(max_length=80)
    start = models.TimeField()
    end = models.TimeField()
    created_by = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="shift_templates")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["name"], name="unique_shift_template_name")]


class WeekTemplate(models.Model):
    """A named snapshot of one week's saved schedule; day offsets map onto a target week."""
    name = models.CharField(max_length=80)
    rows = models.JSONField(default=list)  # [{day_offset, employee, kind, start, end}]
    created_by = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="week_templates")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["name"], name="unique_week_template_name")]


class Audit(models.Model):
    # actor is NULL only for system-originated rows (background pre-screen, etc.).
    actor = models.ForeignKey(Account, null=True, on_delete=models.PROTECT)
    role = models.CharField(max_length=12)
    action = models.CharField(max_length=32)
    object = models.CharField(max_length=80)
    result = models.CharField(max_length=40)
    at = models.DateTimeField(auto_now_add=True)
    details = models.JSONField(default=dict)

    class Meta:
        # Range scans on the Owner activity log and the operations summary.
        indexes = [models.Index(fields=["at"]),
                   models.Index(fields=["object", "-at"]),
                   models.Index(fields=["action", "at"])]


class SideworkSection(models.Model):
    name = models.CharField(max_length=80)
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)


class TaskTemplate(models.Model):
    section = models.ForeignKey(SideworkSection, on_delete=models.PROTECT, related_name="templates")
    slot = models.CharField(max_length=10, choices=[(s, s) for s in ("opening", "midshift", "closing")])
    title = models.CharField(max_length=120)
    standard = models.TextField(blank=True, default="")
    evidence_requirement = models.TextField(blank=True, default="")
    photo_policy = models.CharField(max_length=10, choices=[("optional", "optional"), ("required", "required")], default="optional")
    reference_photo_ids = models.JSONField(default=list)
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)
    # Multiple tasks per section and slot are allowed (approved 2026-11-30);
    # generation creates one assignment per task template.


class DaySections(models.Model):
    date = models.DateField(unique=True)
    sections = models.ManyToManyField(SideworkSection, blank=True, related_name="enabled_days")
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(Account, null=True, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)


class AssignmentRun(models.Model):
    date = models.DateField()
    schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT)
    schedule_version = models.PositiveIntegerField()
    status = models.CharField(max_length=12, default="failed")
    counts = models.JSONField(default=dict)
    error = models.CharField(max_length=200, blank=True, default="")
    actor = models.ForeignKey(Account, null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["date", "schedule", "schedule_version"], name="unique_sidework_run")]


class Assignment(models.Model):
    date = models.DateField()
    section = models.ForeignKey(SideworkSection, on_delete=models.PROTECT)
    template = models.ForeignKey(TaskTemplate, on_delete=models.PROTECT)
    # Snapshot of the standard at assignment time; template edits never rewrite history.
    section_name = models.CharField(max_length=80)
    slot = models.CharField(max_length=10)
    title = models.CharField(max_length=120)
    standard = models.TextField(blank=True, default="")
    evidence_requirement = models.TextField(blank=True, default="")
    photo_policy = models.CharField(max_length=10, choices=[("optional", "optional"), ("required", "required")], default="optional")
    reference_photo_ids = models.JSONField(default=list)
    employee = models.ForeignKey(Account, null=True, on_delete=models.PROTECT, related_name="sidework_assignments")
    origin = models.CharField(max_length=10, default="auto")
    version = models.PositiveIntegerField(default=1)
    source_schedule = models.ForeignKey(Schedule, null=True, on_delete=models.PROTECT)
    source_version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["date", "template"], name="unique_sidework_assignment")]
        indexes = [models.Index(fields=["employee", "date"])]


class Submission(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name="submissions")
    version = models.PositiveIntegerField()
    employee = models.ForeignKey(Account, on_delete=models.PROTECT)
    note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["assignment", "version"], name="unique_submission_version")]


class Review(models.Model):
    submission = models.OneToOneField(Submission, on_delete=models.PROTECT, related_name="review")
    decision = models.CharField(max_length=10, choices=[("approved", "approved"), ("returned", "returned")])
    reason = models.TextField(blank=True, default="")
    reviewer = models.ForeignKey(Account, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class Photo(models.Model):
    file = models.FileField(upload_to="sidework/")
    kind = models.CharField(max_length=10, choices=[("reference", "reference"), ("evidence", "evidence")])
    content_type = models.CharField(max_length=80)
    name = models.CharField(max_length=180)
    size = models.PositiveIntegerField(default=0)
    uploader = models.ForeignKey(Account, on_delete=models.PROTECT)
    template = models.ForeignKey(TaskTemplate, null=True, on_delete=models.PROTECT)
    submission = models.ForeignKey(Submission, null=True, on_delete=models.PROTECT, related_name="photos")
    created_at = models.DateTimeField(auto_now_add=True)


class Reminder(models.Model):
    sender = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="sent_reminders")
    recipient = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="reminders")
    item_type = models.CharField(max_length=20, choices=[("assignment", "assignment"), ("day", "day")])
    item_key = models.CharField(max_length=40)
    # Snapshot shown in the reminder list; never written back to business records.
    item_label = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True)
    read_by = models.ForeignKey(Account, null=True, on_delete=models.PROTECT, related_name="read_reminders")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["recipient", "item_type", "item_key"],
                                               name="unique_recipient_reminder_item")]
        indexes = [models.Index(fields=["recipient", "read_at"])]


class Prescreen(models.Model):
    """One mock pre-screen result per submission version; advisory to managers only."""
    submission = models.OneToOneField(Submission, on_delete=models.PROTECT, related_name="prescreen")
    status = models.CharField(max_length=12, default="pending")
    engine = models.CharField(max_length=20, blank=True, default="")
    source = models.CharField(max_length=12, default="mock")
    findings = models.JSONField(default=list)
    error = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["status", "created_at"])]
