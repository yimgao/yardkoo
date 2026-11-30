import os

from django.conf import settings
from django.urls import path
from django.contrib.staticfiles.views import serve
from schedule import views
urlpatterns = [
    path("", views.home), path("login/", views.login_page), path("logout/", views.logout_page),
    path("profile/", views.profile), path("api/me", views.me),
    path("api/availability", views.availability_api),
    path("api/availability/board", views.availability_board_api),
    path("api/availability/reset", views.availability_reset_api),
    path("api/schedule", views.schedule_api), path("api/check", views.check_api),
    path("api/publish", views.publish_api), path("api/shifts", views.shifts_api),
    path("api/shifts/<int:pk>", views.shift_api), path("api/audit", views.audit_api),
    path("sidework/", views.sidework_page), path("reviews/", views.reviews_page),
    path("accounts/", views.accounts_page), path("api/accounts", views.accounts_api),
    path("availability/", views.availability_board_page),
    path("my-availability/", views.my_availability_page),
    path("my-sidework/", views.my_sidework_page),
    path("overview/", views.overview_page), path("reminders/", views.reminders_page),
    path("api/overview/summary", views.overview_summary_api),
    path("api/overview/audit", views.overview_audit_api),
    path("api/overview/remind", views.overview_remind_api),
    path("api/reminders", views.reminders_api),
    path("api/reminders/read", views.reminder_read_api),
    path("api/shift-types", views.shift_types_api),
    path("api/shift-templates", views.shift_templates_api),
    path("api/week-templates", views.week_templates_api),
    path("api/sidework/templates", views.sidework_templates_api),
    path("api/sidework/sections", views.sidework_sections_api),
    path("api/sidework/tasks", views.sidework_tasks_api),
    path("api/sidework/day", views.sidework_day_api),
    path("api/sidework/day-sections", views.sidework_day_sections_api),
    path("api/sidework/assign", views.sidework_assign_api),
    path("api/sidework/mine", views.sidework_mine_api),
    path("api/sidework/submit", views.sidework_submit_api),
    path("api/sidework/reviews", views.sidework_reviews_api),
    path("api/sidework/review", views.sidework_review_api),
    path("api/sidework/reassign", views.sidework_reassign_api),
    path("api/sidework/photo", views.sidework_photo_upload),
    path("api/sidework/photo/<int:pk>", views.sidework_photo),
    # Local development only: Django must not serve static files in production.
]

if settings.DEBUG or os.environ.get("YARDKOO_SERVE_STATIC", "0") == "1":
    urlpatterns.append(path("static/<path:path>", serve, {"insecure": True}))
