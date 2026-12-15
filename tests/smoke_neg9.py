"""Read-only same-origin proxy/gate checks; never supplies real credentials."""

import json
import re
import sys
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

base = "http://127.0.0.1:8080"
client = build_opener(HTTPCookieProcessor(CookieJar()))


def request(path, data=None, headers=None):
    try:
        response = client.open(Request(base + path, data=data, headers=headers or {}), timeout=8)
    except HTTPError as error:
        response = error
    return response.status, response.headers, response.read(1048576)


if len(sys.argv) > 1:
    expected = int(sys.argv[1])
    status, _, _ = request("/health/ready/")
    assert status == expected, (status, expected)
    print(json.dumps({"readiness": status}))
else:
    results = {}
    for path in (
        "/",
        "/consumer/debts/00000000-0000-4000-8000-000000000001",
        "/backoffice/policies",
    ):
        status, headers, body = request(path)
        assert status == 200 and b'<div id="root">' in body
        assert "no-store" in headers["Cache-Control"]
        csp = headers["Content-Security-Policy"]
        assert "script-src 'self'" in csp and "unsafe-eval" not in csp
        assert headers["X-Frame-Options"] == "DENY"
        results[path] = status
    asset = re.search(rb'src="(/assets/[^"]+\.js)"', body)
    assert asset
    status, _, asset_body = request(asset[1].decode())
    assert status == 200 and b'<div id="root">' not in asset_body
    results["hashed_asset"] = status
    for path, expected in (
        ("/api/v1/not-a-real-route/", 404),
        ("/api/v1/consumer/debts/", 503),
        ("/api/v1/auth/context/", 403),
        ("/health/live/", 200),
        ("/health/ready/", 200),
    ):
        status, _, body = request(path)
        assert status == expected and b'<div id="root">' not in body
        results[path] = status
    status, headers, body = request("/api/v1/auth/csrf/")
    assert status == 200 and "samesite=lax" in headers["Set-Cookie"].lower()
    token = json.loads(body)["csrf_token"]
    payload = json.dumps(
        {"username": "synthetic-smoke-unknown", "password": "synthetic-invalid"}
    ).encode()
    status, _, _ = request(
        "/api/v1/auth/login/", payload, {"Content-Type": "application/json", "Origin": base}
    )
    assert status == 403
    status, _, body = request(
        "/api/v1/auth/login/",
        payload,
        {"Content-Type": "application/json", "Origin": base, "X-CSRFToken": token},
    )
    assert status == 403 and json.loads(body)["code"] == "invalid_credentials"
    results["csrf_missing_rejected"] = True
    results["csrf_validated_before_credentials"] = True
    status, _, _ = request(
        "/api/v1/consumer/auth/exchange/", b"x" * 1025, {"Content-Type": "application/json"}
    )
    assert status == 413
    results["consumer_ingress_limit"] = status
    print(json.dumps(results, indent=2))
