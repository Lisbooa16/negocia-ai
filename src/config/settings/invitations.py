from django.core.exceptions import ImproperlyConfigured


def invitation_settings(env):
    names_and_defaults = (
        ("INVITATION_TTL_SECONDS", 86400),
        ("INVITATION_MANAGER_LIMIT", 20),
        ("INVITATION_TENANT_LIMIT", 100),
        ("INVITATION_ORIGIN_LIMIT", 10),
        ("INVITATION_TOKEN_LIMIT", 10),
        ("INVITATION_ISSUE_WINDOW_SECONDS", 3600),
        ("INVITATION_ACCEPT_WINDOW_SECONDS", 300),
    )
    values = tuple(env.int(name, default=default) for name, default in names_and_defaults)
    if any(value <= 0 for value in values):
        raise ImproperlyConfigured("Invitation limits, windows and TTL must be positive.")
    return values


def email_settings(env, default_backend):
    timeout = env.int("EMAIL_TIMEOUT", default=10)
    if timeout <= 0:
        raise ImproperlyConfigured("EMAIL_TIMEOUT must be finite and positive.")
    return (
        env("EMAIL_BACKEND", default=default_backend),
        env("EMAIL_HOST", default="localhost"),
        env.int("EMAIL_PORT", default=587),
        env("EMAIL_HOST_USER", default=""),
        env("EMAIL_HOST_PASSWORD", default=""),
        env.bool("EMAIL_USE_TLS", default=True),
        timeout,
        env("DEFAULT_FROM_EMAIL", default="noreply@example.com"),
    )
