import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SECRET = "production-test-value-only-0123456789-abcdefghijklmnopqrstuvwxyz"


def run_production(extra, code="import django; django.setup()"):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("DJANGO_") and key not in {"DATABASE_URL", "REDIS_URL"}
    }
    env.update(
        {
            "PYTHONPATH": str(ROOT / "src"),
            "DJANGO_SETTINGS_MODULE": "config.settings.production",
            "CUSTOMER_CPF_HMAC_KEY": "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=",
            "CUSTOMER_CPF_HMAC_KEY_VERSION": "v1",
            **extra,
        }
    )
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)


def test_production_ignores_local_dotenv(tmp_path):
    shutil.copytree(ROOT / "src/config", tmp_path / "src/config")
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        f"DJANGO_SECRET_KEY={SECRET}\n"
        "DJANGO_ALLOWED_HOSTS=api.example.com\n"
        "DATABASE_URL=postgresql://test:test@localhost/test\n",
        encoding="utf-8",
    )
    result = run_production(
        {
            "PYTHONPATH": os.pathsep.join([str(tmp_path / "src"), str(ROOT / "src")]),
        }
    )
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


@pytest.mark.parametrize(
    ("extra", "missing"),
    [
        ({}, "DJANGO_SECRET_KEY"),
        ({"DJANGO_SECRET_KEY": SECRET}, "DJANGO_ALLOWED_HOSTS"),
        ({"DJANGO_SECRET_KEY": SECRET, "DJANGO_ALLOWED_HOSTS": "api.example.com"}, "DATABASE_URL"),
    ],
)
def test_required_production_configuration(extra, missing):
    result = run_production(extra)
    assert result.returncode != 0
    assert missing in result.stderr


@pytest.mark.parametrize("redis_url", [None, "", "   "])
def test_production_requires_redis(redis_url):
    extra = {
        "DJANGO_SECRET_KEY": SECRET,
        "DJANGO_ALLOWED_HOSTS": "api.example.com",
        "DATABASE_URL": "postgresql://test:test@localhost:5432/test",
    }
    if redis_url is not None:
        extra["REDIS_URL"] = redis_url

    result = run_production(extra)

    assert result.returncode != 0
    assert "REDIS_URL must be configured" in result.stderr


@pytest.mark.parametrize("enabled", ["False", "True"])
def test_production_docs_and_debug(enabled):
    result = run_production(
        {
            "DJANGO_SECRET_KEY": SECRET,
            "DJANGO_ALLOWED_HOSTS": "testserver",
            "DATABASE_URL": "postgresql://test:test@localhost:5432/test",
            "REDIS_URL": "redis://localhost:6379/0",
            "DJANGO_API_DOCS_ENABLED": enabled,
            "DJANGO_DEBUG": "True",
        },
        """import django; django.setup()
from django.conf import settings
from django.test import Client
client = Client()
print(__import__('json').dumps({'debug': settings.DEBUG, 'live': client.get('/health/live/').status_code, 'responses': [client.get(url, secure=True).status_code for url in ['/api/v1/schema/', '/api/v1/docs/']]}))
""",
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["debug"] is False
    assert data["live"] == 200
    assert data["responses"] == ([403, 403] if enabled == "True" else [404, 404])


def test_production_session_cookie_policy():
    result = run_production(
        {
            "DJANGO_SECRET_KEY": SECRET,
            "DJANGO_ALLOWED_HOSTS": "testserver",
            "DATABASE_URL": "postgresql://test:test@localhost/test",
            "REDIS_URL": "redis://localhost:6379/0",
        },
        "import django; django.setup(); from django.conf import settings; "
        "print(__import__('json').dumps([settings.SESSION_ENGINE, settings.SESSION_COOKIE_SECURE, "
        "settings.CSRF_COOKIE_SECURE, settings.SESSION_COOKIE_HTTPONLY, settings.SESSION_COOKIE_SAMESITE, settings.SESSION_COOKIE_AGE]))",
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [
        "django.contrib.sessions.backends.db",
        True,
        True,
        True,
        "Lax",
        28800,
    ]


@pytest.mark.parametrize(
    "key,version",
    [
        ("", "v1"),
        ("invalid!", "v1"),
        ("c2hvcnQ=", "v1"),
        ("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=", ""),
        ("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=", "invalid/version"),
    ],
)
def test_production_requires_customer_key(key, version):
    result = run_production(
        {
            "DJANGO_SECRET_KEY": SECRET,
            "DJANGO_ALLOWED_HOSTS": "api.example.com",
            "DATABASE_URL": "postgresql://test:test@localhost/test",
            "REDIS_URL": "redis://localhost:6379/0",
            "CUSTOMER_CPF_HMAC_KEY": key,
            "CUSTOMER_CPF_HMAC_KEY_VERSION": version,
        }
    )
    assert result.returncode != 0
    assert "CUSTOMER_CPF_HMAC_KEY" in result.stderr
