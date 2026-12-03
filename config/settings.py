from pathlib import Path

import environ
from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY = env("DJANGO_SECRET_KEY", default="dev-insecure-key")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "rest_framework",
    "apps.core",
    "apps.knowledge",
    "apps.research",
    "apps.students",
    "apps.qa",
    "apps.bot",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves /static/ (admin CSS/JS) from gunicorn
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {"default": env.db("DATABASE_URL", default="postgres://navigator:navigator@localhost:5432/navigator")}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "uz"
TIME_ZONE = "Asia/Tashkent"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# Behind nginx (TLS terminated there): trust X-Forwarded-Proto, secure cookies when not DEBUG.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_HTTPONLY = True
STATIC_ROOT = BASE_DIR / "staticfiles"

REST_FRAMEWORK = {
    # The web app authenticates with its own "Authorization: Bearer <web session>" header (apps.students.auth),
    # never with Django's session cookie. Without this, a browser that is also logged into /admin/ sends the
    # admin cookie, DRF's SessionAuthentication kicks in and every POST fails with "CSRF Failed" (403).
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.LimitOffsetPagination",
    "PAGE_SIZE": 50,
}

REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}

# --- Celery -----------------------------------------------------------------
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_ROUTES = {
    "research.run_agent": {"queue": "research"},
    "research.discover": {"queue": "research"},
}
# A visibility timeout longer than the longest agent run, so Redis doesn't redeliver a running task.
CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": 6 * 3600}
CELERY_BEAT_SCHEDULE = {
    "refresh-stale-facts": {"task": "research.refresh_stale_facts", "schedule": crontab(minute=15, hour="*/6")},
    "mark-stale-facts": {"task": "research.mark_stale_facts", "schedule": crontab(minute=0, hour="*/6")},
    "advance-grant-deadlines": {"task": "knowledge.advance_grant_deadlines", "schedule": crontab(minute=30, hour=3)},
    "send-daily-tasks": {"task": "students.send_daily_tasks", "schedule": crontab(minute=0, hour=9)},
}

# --- LLM via OpenRouter / research ------------------------------------------------
# The key is read from KEY (as set in .env); OPENROUTER_API_KEY also works.
OPENROUTER_API_KEY = env("KEY", default="") or env("OPENROUTER_API_KEY", default="")
# Cheap but accurate at tool use and verbatim quoting; change per role if needed.
RESEARCH_MODEL = env("RESEARCH_MODEL", default="anthropic/claude-haiku-5.5")
RESEARCH_REASONING = env("RESEARCH_REASONING", default="medium")
ASSIST_MODEL = env("ASSIST_MODEL", default="anthropic/claude-haiku-5.5")
# Hard spend cap across all LLM + web-search calls (USD). Work pauses when reached; raise it after topping up.
# OpenAI-compatible endpoint for all calls that don't need OpenRouter server tools (Q&A, consensus judge,
# refresh extraction). Research agents keep OpenRouter because they use its web search.
CHATBOT_LLM_URL = env("CHATBOT_LLM_URL", default="").rstrip("/")
CHATBOT_LLM_MODEL = env("CHATBOT_LLM_MODEL", default="")
CHATBOT_LLM_KEY = env("CHATBOT_LLM_KEY", default="")
# AI assistant: the only limit — tokens (prompt + completion) per student per day, shared by bot + website.
CHAT_TOKENS_PER_DAY = env.int("CHAT_TOKENS_PER_DAY", default=60_000)
# Coins: earned by finishing plan steps; spent on +1 daily AI limit (once per day).
COIN_PRICE_EXTRA_LIMIT = env.int("COIN_PRICE_EXTRA_LIMIT", default=50)
# Owner decision (2026-11-30): one evidence-checked source is enough to approve a fact. Set to 0 to require
# each attribute's min_sources independent domains again (critical ones then wait for moderators).
FACT_SINGLE_SOURCE_OK = env.bool("FACT_SINGLE_SOURCE_OK", default=True)
LLM_BUDGET_USD = env.float("LLM_BUDGET_USD", default=2.80)
LLM_MIN_BALANCE_USD = env.float("LLM_MIN_BALANCE_USD", default=0.05)
# OpenRouter web search server tool: Parallel "basic" = $0.005 per search, broad language support.
WEB_SEARCH_TOOL = {"type": "openrouter:web_search",
                   "parameters": {"engine": env("SEARCH_ENGINE", default="parallel"), "mode": "basic",
                                  "max_results": 5, "max_characters": 1500}}
# Searches dominate cost: after this many per agent, the agent keeps working with fetch_page only.
AGENT_MAX_SEARCHES = env.int("AGENT_MAX_SEARCHES", default=12)
# OpenRouter otherwise lets one request run up to 30 searches on its own.
SEARCHES_PER_TURN = env.int("SEARCHES_PER_TURN", default=2)
FETCH_CHUNK_CHARS = 12000
AGENTS_PER_OBJECT = env.int("AGENTS_PER_OBJECT", default=2)
# Stop criterion: an agent stops after this many consecutive sources yield no new verified facts.
SATURATION_SOURCES = env.int("SATURATION_SOURCES", default=3)
# Safety valve against runaway loops only (not a budget): max model turns per agent.
AGENT_MAX_TURNS = env.int("AGENT_MAX_TURNS", default=60)
RESEARCH_AUTO_TRIGGER = env.bool("RESEARCH_AUTO_TRIGGER", default=False)  # paid agents only on purpose
EVIDENCE_MIN_QUOTE_CHARS = 12
HTTP_USER_AGENT = "Mozilla/5.0 (compatible; OpportunityNavigatorBot/1.0; +evidence-check)"
LOW_CONFIDENCE_THRESHOLD = 0.6

# Universities / grants discovered per country during bootstrap.
DISCOVERY_UNIVERSITIES_PER_COUNTRY = env.int("DISCOVERY_UNIVERSITIES_PER_COUNTRY", default=8)
DISCOVERY_GRANTS_PER_COUNTRY = env.int("DISCOVERY_GRANTS_PER_COUNTRY", default=8)

# Editable seed list: iso2, English name, Uzbek name, local languages (ISO 639-1).
BOOTSTRAP_COUNTRIES = [
    ("KR", "South Korea", "Janubiy Koreya", ["ko"]),
    ("DE", "Germany", "Germaniya", ["de"]),
    ("TR", "Turkey", "Turkiya", ["tr"]),
    ("RU", "Russia", "Rossiya", ["ru"]),
    ("CN", "China", "Xitoy", ["zh"]),
    ("JP", "Japan", "Yaponiya", ["ja"]),
    ("US", "USA", "AQSH", ["en"]),
    ("GB", "United Kingdom", "Buyuk Britaniya", ["en"]),
    ("IT", "Italy", "Italiya", ["it"]),
    ("PL", "Poland", "Polsha", ["pl"]),
    ("HU", "Hungary", "Vengriya", ["hu"]),
    ("MY", "Malaysia", "Malayziya", ["ms"]),
    ("CZ", "Czechia", "Chexiya", ["cs"]),
    ("LV", "Latvia", "Latviya", ["lv"]),
    ("LT", "Lithuania", "Litva", ["lt"]),
    # --- added 2026-11-30
    ("AE", "United Arab Emirates", "BAA", ["ar", "en"]),
    ("SA", "Saudi Arabia", "Saudiya Arabistoni", ["ar"]),
    ("QA", "Qatar", "Qatar", ["ar", "en"]),
    ("EG", "Egypt", "Misr", ["ar"]),
    ("KZ", "Kazakhstan", "Qozog'iston", ["kk", "ru"]),
    ("BN", "Brunei", "Bruney", ["ms", "en"]),
    ("CA", "Canada", "Kanada", ["en", "fr"]),
    ("AU", "Australia", "Avstraliya", ["en"]),
    ("NZ", "New Zealand", "Yangi Zelandiya", ["en"]),
    ("SG", "Singapore", "Singapur", ["en"]),
    ("HK", "Hong Kong", "Gonkong", ["zh", "en"]),
    ("TW", "Taiwan", "Tayvan", ["zh"]),
    ("ID", "Indonesia", "Indoneziya", ["id"]),
    ("NL", "Netherlands", "Niderlandiya", ["nl", "en"]),
    ("FR", "France", "Fransiya", ["fr"]),
    ("IE", "Ireland", "Irlandiya", ["en"]),
    ("ES", "Spain", "Ispaniya", ["es"]),
    ("AT", "Austria", "Avstriya", ["de"]),
    ("CH", "Switzerland", "Shveytsariya", ["de", "fr", "it"]),
    ("SE", "Sweden", "Shvetsiya", ["sv"]),
    ("FI", "Finland", "Finlyandiya", ["fi", "sv"]),
    ("RO", "Romania", "Ruminiya", ["ro"]),
]

# Approximate USD rates, used only for budget matching / comparison (never shown as a sourced fact).
FX_TO_USD = env.json(
    "FX_TO_USD",
    default={
        "USD": 1, "EUR": 1.08, "GBP": 1.27, "KRW": 0.00073, "TRY": 0.029, "RUB": 0.011, "CNY": 0.14,
        "JPY": 0.0066, "PLN": 0.25, "HUF": 0.0027, "MYR": 0.22, "CZK": 0.043, "UZS": 0.000079,
        "AED": 0.272, "SAR": 0.267, "QAR": 0.275, "EGP": 0.02, "KZT": 0.002, "BND": 0.75, "CAD": 0.72,
        "AUD": 0.65, "NZD": 0.59, "SGD": 0.75, "HKD": 0.128, "TWD": 0.031, "IDR": 0.000062, "CHF": 1.13,
        "SEK": 0.095, "RON": 0.22,
    },
)

# Backward plan template: (step key, Uzbek title, days before deadline).
PLAN_TEMPLATE = [
    ("ielts", "IELTS imtihonini topshirish (natija + qayta topshirish uchun zaxira)", 90),
    ("letters", "Tavsiya xatlarini so'rash (o'qituvchi/rahbarga)", 60),
    ("documents", "Hujjatlarni tarjima va notarial tasdiqlash", 50),
    ("essay_draft", "Motivatsion xat / esse qoralamasi", 45),
    ("essay_final", "Esseni yakunlash va tekshirtirish", 21),
    ("submit", "Arizani topshirish", 7),
]

VOYAGE_API_KEY = env("VOYAGE_API_KEY", default="")
EMBEDDING_MODEL = env("EMBEDDING_MODEL", default="voyage-3.5")
EMBEDDING_DIM = 1024
QA_CACHE_MAX_DISTANCE = 0.08

TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN", default="")
TELEGRAM_BOT_USERNAME = env("TELEGRAM_BOT_USERNAME", default="opportunitynavigatorbot")
WEB_LOGIN_TTL_MIN = 15
WEB_SESSION_DAYS = 60

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"httpx": {"level": "WARNING"}},
}
