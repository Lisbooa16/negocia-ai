from .base import *  # noqa: F403
from .persistence import configure_cache, configure_database

SECRET_KEY = "test-only-key-not-for-deployment"
DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
API_DOCS_ENABLED = True
SPECTACULAR_SETTINGS = {
    **SPECTACULAR_SETTINGS,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
}


DATABASES = {"default": env.db("TEST_DATABASE_URL", default="sqlite:///:memory:")}
CACHES = configure_cache(env, "negocia-test", url_variable="TEST_REDIS_URL")
LOGIN_REDIS_URL = env("TEST_REDIS_URL", default="")
DATABASES["default"] = configure_database(DATABASES["default"], env)

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Dedicated synthetic key, never inherited from a developer or deployment secret.
CUSTOMER_CPF_HMAC_KEY = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
CUSTOMER_CPF_HMAC_KEY_VERSION = "v1"
