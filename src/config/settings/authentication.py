import environ
from django.core.exceptions import ImproperlyConfigured


def login_settings(env: environ.Env) -> tuple[int, int, int, int, str]:
    values = (
        env.int("SESSION_COOKIE_AGE", default=28800),
        env.int("LOGIN_ACCOUNT_LIMIT", default=5),
        env.int("LOGIN_ORIGIN_LIMIT", default=30),
        env.int("LOGIN_WINDOW_SECONDS", default=300),
    )
    if min(values) <= 0:
        raise ImproperlyConfigured("Session duration and login limits must be positive.")
    return (*values, env("LOGIN_RATE_HMAC_KEY", default=""))
