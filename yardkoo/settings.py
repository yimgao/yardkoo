import os
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent
# Local-only key lives outside source control and survives restart.
key_path = BASE_DIR / ".local-secret"
if not os.environ.get("DJANGO_SECRET_KEY") and not key_path.exists():
    import secrets
    try:
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f: f.write(secrets.token_urlsafe(64))
    except FileExistsError: pass
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or key_path.read_text()
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = [host.strip() for host in
                 os.environ.get("YARDKOO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")
                 if host.strip()]
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "django.contrib.staticfiles", "schedule"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware"]
ROOT_URLCONF = "yardkoo.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [BASE_DIR / "templates"], "APP_DIRS": True, "OPTIONS": {"context_processors": ["django.template.context_processors.request", "django.contrib.auth.context_processors.auth", "schedule.context.checklists_new"]}}]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": os.environ.get("YARDKOO_DB", str(BASE_DIR / "data" / "yardkoo.sqlite3")), "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"}}}
(BASE_DIR / "data").mkdir(exist_ok=True)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "schedule.Account"
AUTH_PASSWORD_VALIDATORS = []
TIME_ZONE = os.environ.get("YARDKOO_TIME_ZONE", "America/New_York")
WEEK_START = int(os.environ.get("YARDKOO_WEEK_START", "0"))
if WEEK_START not in range(7): raise ValueError("Invalid week start")
USE_TZ = True
LANGUAGE_CODE = "en-us"
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Sidework images are stored outside the web root and served only through an
# authenticated view; MEDIA_URL is storage config, not a public serving route.
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "data" / "media"
# Development assumption for matching shifts to Opening/Midshift/Closing slots.
# Store hours are not an approved policy yet; change here when they are decided.
SIDEWORK_SLOT_WINDOWS = {"opening": (8 * 60, 12 * 60), "midshift": (12 * 60, 17 * 60),
                         "closing": (17 * 60, 23 * 60)}
# Local mock photo pre-screen for Sidework evidence. Defaults OFF; production must
# keep it OFF until a real, approved model exists. Local demo and tests enable it
# explicitly with YARDKOO_PHOTO_PRESCREEN=1 (see README and specs/05).
PHOTO_PRESCREEN_ENABLED = os.environ.get("YARDKOO_PHOTO_PRESCREEN", "0") == "1"
# Evidence photo retention window in days (0 disables purging). Reference
# images are never purged. Run `manage.py purge_photos` from a scheduler.
SIDEWORK_PHOTO_RETENTION_DAYS = int(os.environ.get("YARDKOO_PHOTO_RETENTION_DAYS", "90"))
LOGIN_URL = "/login/"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
# Production HTTPS: set YARDKOO_SECURE_COOKIES=1 when serving behind a TLS
# terminating proxy. Cookies turn secure-only, plain HTTP redirects to HTTPS,
# and HSTS is announced for one year.
if os.environ.get("YARDKOO_SECURE_COOKIES", "0") == "1":
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Login throttle (see views.login_page): counts are per process in the default
# local-memory cache; point CACHES at a shared backend before multi-worker use.
LOGIN_FAILURE_WINDOW = 15 * 60
LOGIN_FAILURE_LIMIT = 10
