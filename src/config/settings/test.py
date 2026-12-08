from .base import *  # noqa: F403

SECRET_KEY = "test-only-key-not-for-deployment"
DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
API_DOCS_ENABLED = True
SPECTACULAR_SETTINGS = {**SPECTACULAR_SETTINGS, "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"]}

from .persistence import configure_database, configure_cache
DATABASES = {"default": env.db("TEST_DATABASE_URL", default="sqlite:///:memory:")}
CACHES = configure_cache(env, "negocia-test", url_variable="TEST_REDIS_URL")
DATABASES["default"] = configure_database(DATABASES["default"], env)
