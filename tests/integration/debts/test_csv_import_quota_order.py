from unittest.mock import patch

import pytest

from modules.debts.infrastructure.importers.csv_import_parser import CSVImportParser

from .test_csv_import_api import post, url

pytestmark = pytest.mark.django_db
LIMITER = "modules.debts.interfaces.api.import_views.RedisImportRateLimiter.consume_import"


@pytest.mark.parametrize("method,status", [("get", 405), ("head", 405), ("options", 200)])
def test_safe_methods_do_not_consume_import_quota(imports, method, status):
    a, _, _, grouping, client = imports
    with patch(LIMITER) as consume:
        response = getattr(client, method)(url(a, grouping))
    assert response.status_code == status
    consume.assert_not_called()


@pytest.mark.parametrize("csrf", ["missing", "invalid"])
def test_rejected_csrf_does_not_consume_import_quota(imports, client_for, csrf):
    a, _, users, grouping, _ = imports
    client = client_for(users["ma"], csrf=csrf != "missing")
    if csrf == "invalid":
        client.credentials(HTTP_X_CSRFTOKEN="0" * 64)
    with patch(LIMITER) as consume:
        response = post(client, a, grouping)
    assert response.status_code == 403
    consume.assert_not_called()


@pytest.mark.parametrize("role", [None, "oa", "mb", "super"])
def test_unauthorized_posts_do_not_consume_import_quota(imports, client_for, role):
    a, _, users, grouping, _ = imports
    client = client_for(users[role] if role else None)
    with patch(LIMITER) as consume:
        response = post(client, a, grouping)
    assert response.status_code == 403
    consume.assert_not_called()


def test_authorized_posts_and_replays_consume_before_csv_parsing(imports):
    a, _, users, grouping, client = imports
    order = []
    original = CSVImportParser.parse

    def parse(parser, content):
        order.append("csv")
        return original(parser, content)

    with (
        patch(LIMITER, side_effect=lambda *args: order.append("quota")) as consume,
        patch.object(CSVImportParser, "parse", parse),
    ):
        assert post(client, a, grouping).status_code == 201
        assert post(client, a, grouping).status_code == 200
    assert order == ["quota", "csv", "quota", "csv"]
    assert consume.call_count == 2
    consume.assert_called_with(users["ma"].pk, str(a.id))


def test_upload_remains_bounded_before_csrf_and_quota(imports, settings):
    a, _, _, grouping, client = imports
    settings.IMPORT_MAX_FILE_BYTES = 100
    with patch(LIMITER) as consume:
        response = post(client, a, grouping)
    assert response.status_code == 413
    consume.assert_not_called()
