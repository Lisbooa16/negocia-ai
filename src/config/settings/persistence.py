from django.core.exceptions import ImproperlyConfigured


def configure_database(database, env):
    if database["ENGINE"] == "django.db.backends.postgresql":
        timeout = env.int("DATABASE_CONNECT_TIMEOUT", default=2)
        database.setdefault("OPTIONS", {}).update(
            connect_timeout=timeout,
            options=f"-c statement_timeout={env.int('DATABASE_STATEMENT_TIMEOUT_MS', default=2000)}",
        )
    return database


def configure_cache(env, prefix, required=False, url_variable="REDIS_URL"):
    url = env(url_variable, default="").strip()

    if required and not url:
        raise ImproperlyConfigured(f"{url_variable} must be configured.")
    return {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache"
            if url
            else "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": url or prefix,
            "TIMEOUT": env.int("CACHE_TTL", default=300),
            "KEY_PREFIX": env("CACHE_KEY_PREFIX", default=prefix),
            **(
                {
                    "OPTIONS": {
                        "socket_connect_timeout": env.float("REDIS_CONNECT_TIMEOUT", default=2),
                        "socket_timeout": env.float("REDIS_SOCKET_TIMEOUT", default=2),
                    }
                }
                if url
                else {}
            ),
        }
    }
