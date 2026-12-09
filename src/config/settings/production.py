from urllib.parse import unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .customers import validate_customer_key
from .persistence import configure_cache, configure_database

SECRET_KEY = env("DJANGO_SECRET_KEY")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5 or SECRET_KEY.startswith("django-insecure-"):
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be a strong production secret (at least 50 characters)."
    )
DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS")
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must contain explicit production hosts.")
DATABASES = {"default": env.db("DATABASE_URL")}
if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("DATABASE_URL must use PostgreSQL in production.")
DATABASES["default"]["CONN_MAX_AGE"] = 60
API_DOCS_ENABLED = env.bool("DJANGO_API_DOCS_ENABLED", default=False)
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^health/(live|ready)/$"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])


CACHES = configure_cache(env, "negocia-production", required=True)
LOGIN_REDIS_URL = env("REDIS_URL")
DATABASES["default"] = configure_database(DATABASES["default"], env)

if EMAIL_BACKEND != "django.core.mail.backends.smtp.EmailBackend" or EMAIL_TIMEOUT <= 0:
    raise ImproperlyConfigured("Production invitations require SMTP and a finite positive timeout.")
if not INVITATION_ACCEPT_URL.startswith("https://"):
    raise ImproperlyConfigured("INVITATION_ACCEPT_URL must use HTTPS.")

CUSTOMER_CPF_HMAC_KEY = env("CUSTOMER_CPF_HMAC_KEY", default="")
CUSTOMER_CPF_HMAC_KEY_VERSION = env("CUSTOMER_CPF_HMAC_KEY_VERSION", default="")
validate_customer_key(
    CUSTOMER_CPF_HMAC_KEY,
    CUSTOMER_CPF_HMAC_KEY_VERSION,
    other_secrets=(
        SECRET_KEY,
        LOGIN_RATE_HMAC_KEY,
        EMAIL_HOST_PASSWORD,
        DATABASES["default"].get("PASSWORD", ""),
        unquote(urlsplit(LOGIN_REDIS_URL).password or ""),
    ),
)
