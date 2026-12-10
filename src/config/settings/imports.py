from django.core.exceptions import ImproperlyConfigured


def import_settings(env):
    defaults = {
        "IMPORT_MAX_FILE_BYTES": (2097152, 2097152),
        "IMPORT_MAX_ROWS": (1000, 1000),
        "IMPORT_MAX_ERRORS": (100, 100),
        "IMPORT_MAX_FIELD_CHARS": (1024, 1024),
        "IMPORT_RATE_LIMIT_ACTOR": (10, 1000),
        "IMPORT_RATE_LIMIT_TENANT": (30, 10000),
        "IMPORT_RATE_LIMIT_WINDOW_SECONDS": (3600, 86400),
    }
    result = {}
    for name, (default, maximum) in defaults.items():
        value = env.int(name, default=default)
        if not 1 <= value <= maximum:
            raise ImproperlyConfigured(f"Invalid {name}")
        result[name] = value
    return result
