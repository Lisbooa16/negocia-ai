from pathlib import Path

import environ

from .authentication import login_settings
from .imports import import_settings
from .invitations import email_settings, invitation_settings

BASE_DIR = Path(__file__).resolve().parents[3]
env = environ.Env()

DEBUG = False
INSTALLED_APPS = [
    "modules.payments.infrastructure.django.apps.PaymentsConfig",
    "modules.agreements.infrastructure.django.apps.AgreementsConfig",
    "modules.negotiation.infrastructure.django.apps.NegotiationConfig",
    "modules.policy.infrastructure.django.apps.PolicyConfig",
    "modules.consumer_access.infrastructure.django.apps.ConsumerAccessConfig",
    "modules.audit.infrastructure.django.apps.AuditConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "modules.identity.infrastructure.django.apps.IdentityConfig",
    "modules.tenancy.infrastructure.django.apps.TenancyConfig",
    "modules.debts.infrastructure.django.apps.DebtsConfig",
]
MIDDLEWARE = [
    "modules.audit.infrastructure.middleware.correlation.CorrelationMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
AUTH_USER_MODEL = "identity.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "pt-br"
USE_TZ = True
TIME_ZONE = "UTC"
BUSINESS_TIME_ZONE = "America/Sao_Paulo"
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
REST_FRAMEWORK = {
    "EXCEPTION_HANDLER": "modules.identity.interfaces.api.errors.exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Negocia AI API",
    "ENUM_NAME_OVERRIDES": {
        "DebtStatusEnum": "modules.debts.domain.debt.DebtStatus",
        "StatusEnum": ["ACTIVE", "INACTIVE"],
    },
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAdminUser"],
}
API_DOCS_ENABLED = False


# Operational events contain only identifiers, action, result and UTC timestamp.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"tenancy_console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "negocia.identity": {"handlers": ["tenancy_console"], "level": "INFO"},
        "negocia.tenancy": {"handlers": ["tenancy_console"], "level": "INFO"},
    },
}

SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
(
    SESSION_COOKIE_AGE,
    LOGIN_ACCOUNT_LIMIT,
    LOGIN_ORIGIN_LIMIT,
    LOGIN_WINDOW_SECONDS,
    LOGIN_RATE_HMAC_KEY,
) = login_settings(env)
LOGIN_REDIS_URL = ""

CSRF_FAILURE_VIEW = "modules.identity.interfaces.api.errors.csrf_failure"


(
    INVITATION_TTL_SECONDS,
    INVITATION_MANAGER_LIMIT,
    INVITATION_TENANT_LIMIT,
    INVITATION_ORIGIN_LIMIT,
    INVITATION_TOKEN_LIMIT,
    INVITATION_ISSUE_WINDOW_SECONDS,
    INVITATION_ACCEPT_WINDOW_SECONDS,
) = invitation_settings(env)
INVITATION_ACCEPT_URL = env(
    "INVITATION_ACCEPT_URL", default="https://localhost/api/v1/auth/invitations/accept/"
)
(
    EMAIL_BACKEND,
    EMAIL_HOST,
    EMAIL_PORT,
    EMAIL_HOST_USER,
    EMAIL_HOST_PASSWORD,
    EMAIL_USE_TLS,
    EMAIL_TIMEOUT,
    DEFAULT_FROM_EMAIL,
) = email_settings(env, "django.core.mail.backends.smtp.EmailBackend")

# Bounded synchronous CSV imports; settings validated at startup.
_import_config = import_settings(env)
IMPORT_MAX_FILE_BYTES = _import_config["IMPORT_MAX_FILE_BYTES"]
IMPORT_MAX_ROWS = _import_config["IMPORT_MAX_ROWS"]
IMPORT_MAX_ERRORS = _import_config["IMPORT_MAX_ERRORS"]
IMPORT_MAX_FIELD_CHARS = _import_config["IMPORT_MAX_FIELD_CHARS"]
IMPORT_RATE_LIMIT_ACTOR = _import_config["IMPORT_RATE_LIMIT_ACTOR"]
IMPORT_RATE_LIMIT_TENANT = _import_config["IMPORT_RATE_LIMIT_TENANT"]
IMPORT_RATE_LIMIT_WINDOW_SECONDS = _import_config["IMPORT_RATE_LIMIT_WINDOW_SECONDS"]

# Fail closed until approved real verification AND secure delivery are integrated.
CONSUMER_ACCESS_ENABLED = env.bool("CONSUMER_ACCESS_ENABLED", default=False)
CONSUMER_COOKIE_NAME = "negocia_consumer_session"
CONSUMER_COOKIE_PATH = "/api/v1/consumer/"
CONSUMER_COOKIE_SECURE = True
CONSUMER_GRANT_TTL_SECONDS = 600
CONSUMER_SESSION_TTL_SECONDS = 1800
CONSUMER_RATE_HMAC_KEY = env("CONSUMER_RATE_HMAC_KEY", default="")

NEGOTIATION_TTL_SECONDS = env.int("NEGOTIATION_TTL_SECONDS", default=604800)

NEGOTIATION_IDEMPOTENCY_HMAC_KEY = env("NEGOTIATION_IDEMPOTENCY_HMAC_KEY", default="")

# Keep previous versions available for replay; never replace a version's key.
NEGOTIATION_IDEMPOTENCY_HMAC_KEYS = env.json("NEGOTIATION_IDEMPOTENCY_HMAC_KEYS", default={})
NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION = env(
    "NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION", default=""
)
