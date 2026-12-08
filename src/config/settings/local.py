from .base import *  # noqa: F403
from .persistence import configure_cache, configure_database

# Only local development reads .env; process variables retain precedence.
env.read_env(BASE_DIR / ".env", overwrite=False)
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
