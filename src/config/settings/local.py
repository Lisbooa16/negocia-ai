from .base import *  # noqa: F403
from .invitations import email_settings, invitation_settings
from .persistence import configure_cache, configure_database

# Only local development reads .env; process variables retain precedence.
env.read_env(BASE_DIR / ".env", overwrite=False)
CUSTOMER_CPF_HMAC_KEY = env("CUSTOMER_CPF_HMAC_KEY", default="")
CUSTOMER_CPF_HMAC_KEY_VERSION = env("CUSTOMER_CPF_HMAC_KEY_VERSION", default="")
(
    SESSION_COOKIE_AGE,
    LOGIN_ACCOUNT_LIMIT,
    LOGIN_ORIGIN_LIMIT,
    LOGIN_WINDOW_SECONDS,
    LOGIN_RATE_HMAC_KEY,
) = login_settings(env)

SECRET_KEY = env("DJANGO_SECRET_KEY", default="local-development-only-not-for-deployment")
DEBUG = env.bool("DJANGO_DEBUG", default=True)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "[::1]"])
DATABASES = {"default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")}
API_DOCS_ENABLED = True
SPECTACULAR_SETTINGS = {
    **SPECTACULAR_SETTINGS,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
}

CACHES = configure_cache(env, "negocia-local", required=False)
LOGIN_REDIS_URL = env("REDIS_URL", default="")
DATABASES["default"] = configure_database(DATABASES["default"], env)

# Re-read after local .env, preserving process environment precedence.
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
) = email_settings(env, "django.core.mail.backends.console.EmailBackend")
