"""Plain-English reading of existing audit rows for the Owner's activity log.

Only wording changes here: the stored audit rows are never rewritten, and a row
that cannot be described is shown with its raw action rather than guessed at.
"""
from datetime import date

ACTION_LABELS = {
    "save_draft": "Saved draft schedule",
    "publish": "Published schedule",
    "availability_save": "Saved availability",
    "availability_reset": "Reset availability",
    "shift_type_save": "Changed shift times",
    "shift_template_save": "Saved shift template",
    "week_template_save": "Saved week template",
    "week_template_apply": "Applied week template",
    "sidework_section_save": "Saved sidework section",
    "sidework_task_save": "Saved sidework task",
    "sidework_day_sections": "Set sidework sections for a day",
    "sidework_assign": "Generated sidework assignments",
    "sidework_photo_upload": "Uploaded sidework photo",
    "sidework_submit": "Submitted sidework evidence",
    "sidework_redo": "Resubmitted sidework evidence",
    "sidework_review": "Reviewed sidework",
    "manual_assign": "Assigned sidework task",
    "reassign": "Reassigned sidework task",
    "reminder_send": "Sent reminder",
    "reminder_read": "Read reminder",
    "account_create": "Created account",
    "account_update": "Updated account",
    "account_password_reset": "Reset password",
    "account_activate": "Reactivated account",
    "account_deactivate": "Deactivated account",
    "account_delete": "Deleted account",
    "prescreen": "Photo pre-screen (system)",
    "photo_purge": "Purged old evidence photos",
}


def human(value):
    text = str(value or "").replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else ""


def _day(value):
    try:
        d = date.fromisoformat(value)
    except (TypeError, ValueError):
        return value or "an unknown date"
    return f"{d:%b} {d.day}, {d.year}"


def _account_id(obj):
    if obj.startswith("account:") and obj[8:].isdigit():
        return int(obj[8:])
    return None


def _verb(result, mapping, fallback):
    return mapping.get(result, fallback)


def describe(row, names):
    """Return a one-line English sentence for an audit row.

    names maps account id -> display name for account-related rows.
    """
    action, result, obj = row.action, row.result, row.object or ""
    d = row.details or {}
    account_name = names.get(_account_id(obj)) or d.get("username") or (f"account #{_account_id(obj)}" if _account_id(obj) else "an account")

    if action == "save_draft":
        return f"saved the draft schedule for the week of {_day(obj)}"
    if action == "publish":
        if result == "published":
            return f"published the schedule for the week of {_day(obj)}"
        return f"could not publish the week of {_day(obj)}: {human(result).lower()}"
    if action == "availability_save":
        week = obj.rsplit(":", 1)[-1]
        return f"saved availability for the week of {_day(week)} (week locked)"
    if action == "availability_reset":
        week = obj.rsplit(":", 1)[-1]
        return f"reset {d.get('employee_name') or 'an employee'}'s availability for the week of {_day(week)}"
        week = obj.rsplit(":", 1)[-1]
        return f"saved availability for the week of {_day(week)}"
    if action == "shift_type_save":
        return f"set the {d.get('kind', 'shift')} shift to {d.get('start', '?')}–{d.get('end', '?')}"
    if action == "shift_template_save":
        return f"{_verb(result, {'created': 'created', 'updated': 'updated', 'deactivated': 'deactivated'}, 'saved')} a shift template"
    if action == "week_template_save":
        return f"{_verb(result, {'created': 'created', 'deactivated': 'deactivated'}, 'saved')} a week template"
    if action == "week_template_apply":
        return "applied a week template to the schedule"
    if action == "sidework_section_save":
        return f"{_verb(result, {'created': 'created', 'updated': 'renamed', 'deactivated': 'deactivated'}, 'saved')} a sidework section"
    if action == "sidework_task_save":
        return f"{_verb(result, {'created': 'created', 'updated': 'updated', 'deactivated': 'deactivated'}, 'saved')} a sidework task"
    if action == "sidework_day_sections":
        return f"set the sidework sections for {_day(obj.split(':', 1)[-1])}"
    if action == "sidework_assign":
        day = _day(obj.split(":", 1)[-1])
        if result == "generated":
            return f"generated sidework assignments for {day}"
        if result == "unchanged":
            return f"checked sidework assignments for {day} (no changes)"
        return f"sidework assignment failed for {day}"
    if action == "sidework_photo_upload":
        return "uploaded a sidework photo"
    if action == "sidework_submit":
        return "submitted sidework evidence"
    if action == "sidework_redo":
        return f"resubmitted sidework evidence (version {d.get('version', '?')})"
    if action == "manual_assign":
        return "assigned a sidework task by hand"
    if action == "reassign":
        return "reassigned a sidework task"
    if action == "sidework_review":
        verdict = "approved" if result == "approved" else "returned"
        reason = f" — {d['reason']}" if d.get("reason") else ""
        return f"{verdict} a sidework task{reason}"
    if action == "reminder_send":
        if result == "sent":
            return f"sent a reminder to {d.get('recipient_name') or 'a manager'}"
        return "tried to send a duplicate reminder (not sent)"
    if action == "reminder_read":
        return "marked a reminder as read"
    if action == "account_create":
        return f"created account {d.get('username', account_name)}"
    if action == "account_update":
        fields = ", ".join(human(f).lower() for f in d.get("fields", [])) or "details"
        return f"updated {account_name} ({fields})"
    if action == "account_password_reset":
        return f"reset the password for {account_name}"
    if action == "account_activate":
        return f"reactivated {account_name}"
    if action == "account_deactivate":
        return f"deactivated {account_name}"
    if action == "account_delete":
        return f"deleted account {d.get('username', account_name)}"
    if action == "photo_purge":
        return f"purged {d.get('count', '?')} evidence photo(s) past {d.get('days', '?')} days"
    if action == "prescreen":
        return f"photo pre-screen {human(result).lower()}"
    label = ACTION_LABELS.get(action)
    return f"{label.lower()} ({human(result).lower()})" if label else f"{human(action).lower()} ({human(result).lower()})"


def action_options(present):
    values = sorted(set(ACTION_LABELS) | set(present))
    return [{"value": v, "label": ACTION_LABELS.get(v, human(v))} for v in values]
