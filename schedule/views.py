import json
from functools import wraps
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, JsonResponse
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST
from .models import Account, Schedule, Shift, Audit, Photo
from . import services, availability, sidework, overview, planning, accounts


def api(roles=None, methods=("GET",)):
    def decorate(fn):
        @wraps(fn)
        def wrapped(request,*a,**kw):
            if not request.user.is_authenticated: return JsonResponse({"error":"authentication_required"},status=401)
            if roles and request.user.role not in roles: return JsonResponse({"error":"forbidden"},status=403)
            if request.method not in methods: return JsonResponse({"error":"method_not_allowed"},status=405)
            try:
                request.payload = json.loads(request.body) if request.method == "POST" else {}
                if not isinstance(request.payload,dict): raise services.Problem("invalid_json")
                return fn(request,*a,**kw)
            except (json.JSONDecodeError,UnicodeDecodeError): return JsonResponse({"error":"invalid_json"},status=400)
            except services.Problem as e: return JsonResponse({"error":e.code},status=e.status)
        return wrapped
    return decorate

# Lightweight login throttle in the default cache: LOGIN_FAILURE_LIMIT failed
# attempts for one username from one address within LOGIN_FAILURE_WINDOW
# lock further attempts out for the rest of the window. Counters are
# per-process until CACHES points at a shared backend (see settings.py).
def _failure_key(request, username):
    address = request.META.get("REMOTE_ADDR", "")
    return f"login-failures:{address}:{(username or '').strip().lower()}"


def _too_many_failures(request, username):
    return (cache.get(_failure_key(request, username), 0) or 0) >= settings.LOGIN_FAILURE_LIMIT


@require_http_methods(["GET","POST"])
def login_page(request):
    def landing(user): return redirect("/overview/" if user.role=="Owner" else "/")
    if request.user.is_authenticated: return landing(request.user)
    error=False
    throttled=False
    if request.method=="POST":
        username=request.POST.get("username","")
        if _too_many_failures(request, username):
            throttled=True
        else:
            user=authenticate(request, username=username, password=request.POST.get("password",""))
            if user:
                cache.delete(_failure_key(request, username))
                login(request,user); return landing(user)
            error=True
            key=_failure_key(request, username)
            cache.set(key, (cache.get(key, 0) or 0) + 1, settings.LOGIN_FAILURE_WINDOW)
    if throttled:
        return render(request,"login.html",{"error":False,"throttled":True,"demo":settings.DEBUG},status=429)
    return render(request,"login.html",{"error":error,"demo":settings.DEBUG})

@require_POST
def logout_page(request):
    logout(request); return redirect("/login/")

@login_required
@require_http_methods(["GET"])
def home(request):
    day=timezone.localdate()
    week=day-timedelta(days=(day.weekday()-settings.WEEK_START)%7)
    return render(request,"schedule.html",{"initial_week":week.isoformat(),"zone":settings.TIME_ZONE,"week_start":settings.WEEK_START,"manager":request.user.role in ("Owner","Manager")})

@login_required
@require_http_methods(["GET"])
def profile(request):
    return render(request,"profile.html",{"manager":request.user.role in ("Owner","Manager")})

@api(("Manager", "Owner"), methods=("POST",))
def availability_reset_api(request):
    return JsonResponse(availability.reset(request.user, request.payload))


@api(("Manager", "Owner"))
def availability_board_api(request):
    return JsonResponse(availability.board(request.user, request.GET.get("week")))


@api(("Employee", "Manager", "Owner"), methods=("GET", "POST"))
def availability_api(request):
    # Validate every supplied selector, including duplicate query parameters.
    for value in request.GET.getlist("employee"):
        availability.employee_value(request.user, value)
    if request.method == "POST":
        return JsonResponse(availability.save(request.user, request.payload))
    return JsonResponse(availability.read(request.user, request.GET.get("week"), request.GET.get("employee")))


@api()
def me(request):
    return JsonResponse({"id":request.user.pk,"role":request.user.role,"language":request.user.language})

@api(("Owner","Manager"), methods=("GET","POST"))
def schedule_api(request):
    if request.method=="POST": return JsonResponse(services.save(request.user,request.payload))
    week=services.week_value(request.GET.get("week"))
    result=services.serialize(Schedule.objects.filter(week=week).first(),week)
    result["employees"]=list(Account.objects.filter(role="Employee",is_active=True).values("id","first_name","last_name"))
    return JsonResponse(result)

@api(("Owner","Manager"),methods=("POST",))
def check_api(request):
    s=services.checked(request.payload)
    return JsonResponse({**services.serialize(s,s.week),"result":"ready"})

@api(("Owner","Manager"),methods=("POST",))
def publish_api(request):
    result=services.publish(request.user,request.payload)
    if isinstance(result,tuple): return JsonResponse(result[0],status=result[1])
    return JsonResponse(result)

def shift_data(s):
    return {"id":s.pk,"employee":s.employee_id,"date":str(s.date),"start":s.start.strftime("%H:%M"),"end":s.end.strftime("%H:%M"),"kind":s.kind,"version":s.version}

@api()
def shifts_api(request):
    week=services.week_value(request.GET.get("week"))
    # Always self-only, even if an employee supplies another account ID.
    if "employee" in request.GET and request.GET["employee"] != str(request.user.pk): return JsonResponse({"error":"forbidden"},status=403)
    shifts=Shift.objects.filter(employee=request.user,schedule__status="published",date__gte=week,date__lt=week+timedelta(days=7)).order_by("date","start")
    return JsonResponse({"week":str(week),"rows":[shift_data(s) for s in shifts]})

@api()
def shift_api(request,pk):
    s=Shift.objects.filter(pk=pk,employee=request.user,schedule__status="published").first()
    if not s: return JsonResponse({"error":"not_found"},status=404)
    return JsonResponse(shift_data(s))

@api(("Owner","Manager"))
def audit_api(request):
    week=services.week_value(request.GET.get("week"))
    rows=Audit.objects.filter(object=str(week)).order_by("-at").values("id","actor__username","role","action","result","at","details")
    return JsonResponse({"entries":list(rows)})


# ---------------------------------------------------------------- Sidework pages

@login_required
@require_http_methods(["GET"])
def sidework_page(request):
    if request.user.role not in ("Owner", "Manager"):
        return redirect("/my-sidework/")
    return render(request, "sidework.html", {"manager": True})


@login_required
@require_http_methods(["GET"])
def reviews_page(request):
    if request.user.role not in ("Owner", "Manager"):
        return redirect("/my-sidework/")
    return render(request, "reviews.html", {"manager": True})


@login_required
@require_http_methods(["GET"])
def availability_board_page(request):
    if request.user.role not in ("Owner", "Manager"):
        return redirect("/my-availability/")
    day=timezone.localdate()
    week=day-timedelta(days=(day.weekday()-settings.WEEK_START)%7)
    return render(request,"availability_board.html",{"initial_week":week.isoformat(),"week_start":settings.WEEK_START})


@login_required
@require_http_methods(["GET"])
def my_availability_page(request):
    if request.user.role not in ("Employee",):
        return redirect("/")
    return render(request, "my_availability.html", {"manager": False})


@login_required
@require_http_methods(["GET"])
def my_sidework_page(request):
    if request.user.role not in ("Employee",):
        return redirect("/sidework/")
    # Opening the checklists page marks newer assignments as seen (nav badge).
    request.user.checklists_seen_at = timezone.now()
    request.user.save(update_fields=["checklists_seen_at"])
    return render(request, "my_sidework.html", {"manager": False})


# ---------------------------------------------------------------- Sidework APIs

@api(("Owner", "Manager"))
def sidework_templates_api(request):
    return JsonResponse(sidework.templates_data(request.user))


@api(("Owner", "Manager"), methods=("POST",))
def sidework_sections_api(request):
    return JsonResponse(sidework.save_section(request.user, request.payload))


@api(("Owner", "Manager"), methods=("POST",))
def sidework_tasks_api(request):
    return JsonResponse(sidework.save_task(request.user, request.payload))


@api(("Owner", "Manager"))
def sidework_day_api(request):
    return JsonResponse(sidework.day_data(request.user, request.GET.get("date")))


@api(("Owner", "Manager"), methods=("GET", "POST"))
def sidework_day_sections_api(request):
    if request.method == "POST":
        return JsonResponse(sidework.save_day_sections(request.user, request.payload))
    data = sidework.day_data(request.user, request.GET.get("date"))
    return JsonResponse({"date": data["date"], "sections": data["sections"],
                         "enabled": data["enabled"], "version": data["day_version"]})


@api(("Owner", "Manager"), methods=("POST",))
def sidework_assign_api(request):
    return JsonResponse(sidework.generate_now(request.user, request.payload.get("date")))


@api(("Employee",))
def sidework_mine_api(request):
    return JsonResponse(sidework.mine_data(request.user, request.GET.get("date")))


@api(("Employee",), methods=("POST",))
def sidework_submit_api(request):
    return JsonResponse(sidework.submit(request.user, request.payload))


@api(("Owner", "Manager"), methods=("GET",))
def sidework_reviews_api(request):
    return JsonResponse(sidework.reviews_data(request.user))


@api(("Owner", "Manager"), methods=("POST",))
def sidework_review_api(request):
    return JsonResponse(sidework.review(request.user, request.payload))


@api(("Owner", "Manager"), methods=("POST",))
def sidework_reassign_api(request):
    return JsonResponse(sidework.reassign(request.user, request.payload))


@require_POST
def sidework_photo_upload(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "authentication_required"}, status=401)
    try:
        return JsonResponse(sidework.upload_photo(request.user, request.FILES.get("file"),
                                                  request.POST.get("kind")))
    except services.Problem as exc:
        return JsonResponse({"error": exc.code}, status=exc.status)


@require_http_methods(["GET"])
def sidework_photo(request, pk):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "authentication_required"}, status=401)
    try:
        photo = sidework.photo_for(request.user, pk)
    except services.Problem as exc:
        return JsonResponse({"error": exc.code}, status=exc.status)
    return FileResponse(photo.file.open("rb"), content_type=photo.content_type,
                        filename=photo.name)


# ---------------------------------------------------------------- Owner Overview

@login_required
@require_http_methods(["GET"])
def overview_page(request):
    if request.user.role != "Owner":
        return redirect("/")
    return render(request, "overview.html", {"manager": True})


@login_required
@require_http_methods(["GET"])
def reminders_page(request):
    if request.user.role != "Manager":
        return redirect("/overview/" if request.user.role == "Owner" else "/")
    return render(request, "reminders.html", {"manager": True})


@api(("Owner",))
def overview_summary_api(request):
    return JsonResponse(overview.summary_data(request.user, request.GET.get("from"), request.GET.get("to")))


@api(("Owner",))
def overview_audit_api(request):
    return JsonResponse(overview.audit_data(
        request.user, request.GET.get("from"), request.GET.get("to"),
        request.GET.get("actor"), request.GET.get("action"), request.GET.get("page")))


@api(("Owner",), methods=("POST",))
def overview_remind_api(request):
    return JsonResponse(overview.remind(request.user, request.payload))


@api(("Manager",))
def reminders_api(request):
    return JsonResponse(overview.reminders_data(request.user))


@api(("Manager",), methods=("POST",))
def reminder_read_api(request):
    return JsonResponse(overview.mark_read(request.user, request.payload))


# ---------------------------------------------------------------- Shift planning

@api(("Employee", "Manager", "Owner"), methods=("GET", "POST"))
def shift_types_api(request):
    if request.method == "POST":
        return JsonResponse(planning.save_type(request.user, request.payload))
    return JsonResponse(planning.types_data(request.user))


@api(("Manager", "Owner"), methods=("GET", "POST"))
def shift_templates_api(request):
    if request.method == "POST":
        return JsonResponse(planning.save_shift_template(request.user, request.payload))
    return JsonResponse(planning.shift_templates_data(request.user))


@api(("Manager", "Owner"), methods=("GET", "POST"))
def week_templates_api(request):
    action = request.payload.get("action") if request.method == "POST" else None
    if action == "preview":
        return JsonResponse(planning.preview_week_template(request.user, request.payload))
    if action == "apply":
        return JsonResponse(planning.apply_week_template(request.user, request.payload))
    if action == "deactivate":
        return JsonResponse(planning.deactivate_week_template(request.user, request.payload))
    if request.method == "POST":
        return JsonResponse(planning.save_week_template(request.user, request.payload))
    return JsonResponse(planning.week_templates_data(request.user))


# ---------------------------------------------------------------- Employee accounts

@login_required
@require_http_methods(["GET"])
def accounts_page(request):
    if request.user.role not in ("Owner", "Manager"):
        return redirect("/")
    return render(request, "accounts.html", {"manager": True})


@api(("Owner", "Manager"), methods=("GET", "POST"))
def accounts_api(request):
    if request.method == "POST":
        action = request.payload.get("action")
        if action == "create":
            return JsonResponse(accounts.create_employee(request.user, request.payload))
        if action == "update":
            return JsonResponse(accounts.update_employee(request.user, request.payload))
        if action == "reset_password":
            return JsonResponse(accounts.reset_password(request.user, request.payload))
        if action == "set_active":
            return JsonResponse(accounts.set_active(request.user, request.payload))
        if action == "delete":
            return JsonResponse(accounts.delete_employee(request.user, request.payload))
        raise services.Problem("invalid_action")
    if "id" in request.GET:
        raw = request.GET["id"]
        return JsonResponse(accounts.read_employee(request.user, int(raw) if raw.isdigit() else 0))
    return JsonResponse(accounts.list_data(request.user))

