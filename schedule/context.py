"""Template context: the employee's unread-checklists badge."""
from .models import Assignment, Shift


def checklists_new(request):
    user = getattr(request, "user", None)
    if not user or not getattr(user, "is_authenticated", False) or user.role != "Employee" or not user.is_active:
        return {}
    worked = Shift.objects.filter(employee=user, schedule__status="published").values_list("date", flat=True)
    queryset = Assignment.objects.filter(employee=user, date__in=worked)
    if user.checklists_seen_at:
        queryset = queryset.filter(created_at__gt=user.checklists_seen_at)
    return {"checklists_new": queryset.count()}
