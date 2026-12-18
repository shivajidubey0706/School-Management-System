import os
import secrets
import sys
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
TESTING = "test" in sys.argv
# Set by Start-Demo.cmd. The demo school lives in its own folder, so it never mixes with real records.
DEMO_SCHOOL = os.environ.get("SCHOOL_DEMO") == "1"
given_folder = os.environ.get("DATA_DIR")
if (BASE_DIR / ".env").is_file() and not TESTING:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env", override=False)
if DEMO_SCHOOL:
    # Email settings in .env are used, but never the real database, uploads, folder or live payment keys.
    for name in ("DATABASE_URL", "S3_BUCKET", "DATA_DIR", "SCHOOL_PRODUCTION"):
        os.environ.pop(name, None)
    if given_folder:
        os.environ["DATA_DIR"] = given_folder
    if not os.environ.get("RAZORPAY_KEY_ID", "").startswith("rzp_test_"):
        os.environ.pop("RAZORPAY_KEY_ID", None)


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DATA_DIR = Path(os.environ.get("DATA_DIR") or BASE_DIR / ("demo-data" if DEMO_SCHOOL else "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
# Render sets RENDER=true on every service, so debug mode can never be left on there by mistake.
ON_RENDER = bool(os.environ.get("RENDER"))
DEBUG = not (ON_RENDER or os.environ.get("SCHOOL_PRODUCTION") == "1")
if DEBUG:
    key_file = DATA_DIR / ".local-key"
    try:
        with key_file.open("x") as key:
            key.write(secrets.token_urlsafe(64))
    except FileExistsError:
        pass
    SECRET_KEY = key_file.read_text()
else:
    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    if len(SECRET_KEY) < 32:
        raise ImproperlyConfigured("Set SECRET_KEY to a long random value in the environment.")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "" if ON_RENDER else "localhost,127.0.0.1,[::1]")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")
if ON_RENDER:
    if os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
        ALLOWED_HOSTS.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])
    CSRF_TRUSTED_ORIGINS += [f"https://{host}" for host in ALLOWED_HOSTS if f"https://{host}" not in CSRF_TRUSTED_ORIGINS]

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "django.contrib.messages", "django.contrib.staticfiles",
    "publicsite", "intake", "records", "office", "assistant", "axes",
]
MIDDLEWARE = [
    "config.middleware.health_check",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "config.middleware.security_headers",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "office.middleware.actor",
    "office.middleware.analytics",
    "axes.middleware.AxesMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "config.context.school",
        "config.dashboard.dashboard",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"
# PostgreSQL when DATABASE_URL is set, otherwise the local SQLite file.
DATABASE_URL = os.environ.get("DATABASE_URL", "")
if DATABASE_URL:
    import dj_database_url
    DATABASES = {"default": dj_database_url.parse(DATABASE_URL, conn_max_age=300, conn_health_checks=True)}
elif ON_RENDER:
    raise ImproperlyConfigured("Set DATABASE_URL. SQLite on Render would lose every record at the next restart.")
else:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "school.sqlite3",
        "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"},
    }}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Rate limits and activity markers are shared between worker processes through this cache.
CACHES = {"default": {
    "BACKEND": "django.core.cache.backends.locmem.LocMemCache" if TESTING
    else "django.core.cache.backends.filebased.FileBasedCache",
    "LOCATION": "" if TESTING else DATA_DIR / "cache",
    "OPTIONS": {"MAX_ENTRIES": 20000},
}}

AUTHENTICATION_BACKENDS = ["axes.backends.AxesStandaloneBackend", "django.contrib.auth.backends.ModelBackend"]
AUTH_PASSWORD_VALIDATORS = [{"NAME": "django.contrib.auth.password_validation." + name} for name in (
    "UserAttributeSimilarityValidator", "MinimumLengthValidator", "CommonPasswordValidator", "NumericPasswordValidator")]
PASSWORD_RESET_TIMEOUT = 3 * 24 * 60 * 60
LOGIN_URL = "/portal/login/"
LOGIN_REDIRECT_URL = "/portal/"
LOGOUT_REDIRECT_URL = "/"

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_ROOT = DATA_DIR / "public-media"
MEDIA_URL = "/media/"
PRIVATE_MEDIA_ROOT = DATA_DIR / "private-media"
if TESTING:
    import tempfile
    MEDIA_ROOT = Path(tempfile.mkdtemp(prefix="school-test-media-"))
    PRIVATE_MEDIA_ROOT = Path(tempfile.mkdtemp(prefix="school-test-private-"))
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

# Uploads go to a private S3-compatible bucket, or into PostgreSQL, or onto the local disk.
# Render's own disk is wiped at every restart, so it is never used for uploads there.
S3 = {name: os.getenv("S3_" + name, "") for name in ("BUCKET", "ENDPOINT_URL", "REGION", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY")}
UPLOADS = "disk" if TESTING else "s3" if S3["BUCKET"] else "database" if DATABASE_URL else "disk"
if UPLOADS == "s3":
    if not (S3["ACCESS_KEY_ID"] and S3["SECRET_ACCESS_KEY"]):
        raise ImproperlyConfigured("S3_BUCKET is set, so S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY are needed too.")
    bucket = {"bucket_name": S3["BUCKET"], "endpoint_url": S3["ENDPOINT_URL"] or None, "region_name": S3["REGION"] or None,
              "access_key": S3["ACCESS_KEY_ID"], "secret_key": S3["SECRET_ACCESS_KEY"]}
    public_files = {"BACKEND": "config.s3.PublicS3Storage", "OPTIONS": {**bucket, "location": "public"}}
    private_files = {"BACKEND": "config.s3.PrivateS3Storage", "OPTIONS": {**bucket, "location": "private"}}
elif UPLOADS == "database":
    public_files = {"BACKEND": "config.storage.DatabaseStorage", "OPTIONS": {"area": "public"}}
    private_files = {"BACKEND": "config.storage.DatabaseStorage", "OPTIONS": {"area": "private"}}
else:
    public_files = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
    private_files = {"BACKEND": "config.storage.PrivateDiskStorage"}
STORAGES = {
    "default": public_files,
    "private": private_files,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage" if DEBUG
                    else "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT = not DEBUG
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SECURE_HSTS_SECONDS = 3600 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_PRELOAD = False
SECURE_REFERRER_POLICY = "same-origin"
BEHIND_PROXY = ON_RENDER or os.getenv("TRUST_HTTPS_PROXY") == "1"
if BEHIND_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Protect both admin and portal password sign-in with shared, persistent counters.
AXES_FAILURE_LIMIT = 8
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_CLIENT_IP_CALLABLE = "config.security.client_ip"
AXES_LOCKOUT_TEMPLATE = "records/locked.html"

# Email. Without a provider nothing is sent, and the office sees every message marked "Not sent".
# "local" saves emails as files on this PC for practice. It exists only in local development.
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
BREVO_API_KEY = os.getenv("BREVO_API_KEY", "")
EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "").strip().lower() or (
    "resend" if RESEND_API_KEY else "brevo" if BREVO_API_KEY else "smtp" if EMAIL_HOST else "local" if DEMO_SCHOOL and DEBUG else "")
MAIL_PROVIDERS = {  # name: (backend, settings it needs)
    "resend": ("config.mail.ResendBackend", ["RESEND_API_KEY", "DEFAULT_FROM_EMAIL"]),
    "brevo": ("config.mail.BrevoBackend", ["BREVO_API_KEY", "DEFAULT_FROM_EMAIL"]),
    "smtp": ("django.core.mail.backends.smtp.EmailBackend", ["EMAIL_HOST"]),
}
if DEBUG:
    MAIL_PROVIDERS["local"] = ("django.core.mail.backends.filebased.EmailBackend", [])
if EMAIL_PROVIDER and EMAIL_PROVIDER not in MAIL_PROVIDERS:
    raise ImproperlyConfigured(f"EMAIL_PROVIDER must be one of: {', '.join(MAIL_PROVIDERS)}.")
mail_backend, mail_needs = MAIL_PROVIDERS.get(EMAIL_PROVIDER, ("", ["EMAIL_PROVIDER"]))
EMAIL_MISSING = [name for name in mail_needs if not os.getenv(name)]
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND") or ("django.core.mail.backends.dummy.EmailBackend" if EMAIL_MISSING else mail_backend)
EMAIL_FILE_PATH = DATA_DIR / "test-emails"
EMAIL_PORT = int(os.getenv("EMAIL_PORT") or "587")
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "1") == "1"
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL") == "1"  # port 465
if EMAIL_USE_SSL:
    EMAIL_USE_TLS = False
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL") or EMAIL_HOST_USER or "webmaster@localhost"
EMAIL_REPLY_TO = os.getenv("EMAIL_REPLY_TO", "")
EMAIL_IN_BACKGROUND = not TESTING  # pages do not wait for the provider
EMAIL_EVERY_LOGIN = os.getenv("EMAIL_EVERY_LOGIN", "1") == "1"  # "0" emails only sign-ins from a new browser
# Addresses such as name@example.test can never receive email, so nothing is submitted for them.
EMAIL_SKIP_RESERVED = not TESTING
# Emails for the five demo sign-in accounts go here instead, so a demonstration can show them arriving.
DEMO_EMAIL_TO = os.getenv("DEMO_EMAIL_TO", "")
# Links in emails need the full address of the website.
SITE_URL = (os.getenv("SITE_URL") or (f"https://{os.environ['RENDER_EXTERNAL_HOSTNAME']}" if os.getenv("RENDER_EXTERNAL_HOSTNAME") else "")
            or (f"http://127.0.0.1:{os.getenv('SCHOOL_PORT') or 8000}" if DEBUG else f"https://{ALLOWED_HOSTS[0]}" if ALLOWED_HOSTS else "")).rstrip("/")
SCHOOL_OFFICE_EMAIL = os.getenv("SCHOOL_OFFICE_EMAIL", "")

# Demo content on a public server is opt-in: "website" (sample wording), "full" (also a few fictional people)
# or "school" (500 fictional students, see seed_demo_school).
DEMO_DATA = os.getenv("DEMO_DATA", "")
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "")
DEMO_ADMIN_PASSWORD = os.getenv("DEMO_ADMIN_PASSWORD", "")  # creates demo.admin online as well

# AI chatbot. Without a key the assistant answers from the saved FAQs only.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "") if not TESTING else ""
CHATBOT_MODEL = os.getenv("CHATBOT_MODEL") or "claude-opus-5-5"
CHATBOT_DAILY_LIMIT = int(os.getenv("CHATBOT_DAILY_LIMIT") or "500")

# Razorpay. Without keys, only DEMO students can use clearly labelled demo payments.
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")

LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
        "file": {"class": "logging.handlers.RotatingFileHandler", "filename": DATA_DIR / "school.log",
                 "maxBytes": 1_000_000, "backupCount": 3, "formatter": "plain", "delay": True, "encoding": "utf-8"},
    },
    "root": {"handlers": ["console"] if TESTING or ON_RENDER else ["console", "file"], "level": "ERROR" if TESTING else "WARNING"},
}
