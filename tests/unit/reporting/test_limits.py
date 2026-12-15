import pytest

from modules.reporting.limits import ReportingUnavailable, consume


@pytest.mark.parametrize("result", [None, [], ["1", "60"], [True, 60], [0, 60], [1, -1], [1, 61]])
def test_invalid_redis_quota_response_fails_closed(settings, monkeypatch, result):
    settings.LOGIN_REDIS_URL = "redis://synthetic/0"

    class Client:
        closed = False

        def eval(self, *args):
            return result

        def close(self):
            self.closed = True

    client = Client()
    monkeypatch.setattr("modules.reporting.limits.Redis.from_url", lambda *args, **kwargs: client)
    with pytest.raises(ReportingUnavailable):
        consume(1, "synthetic-tenant")
    assert client.closed


def test_missing_redis_configuration_fails_closed(settings):
    settings.LOGIN_REDIS_URL = ""
    with pytest.raises(ReportingUnavailable):
        consume(1, "synthetic-tenant")


def test_unsupported_database_does_not_release_financial_metrics(monkeypatch):
    from types import SimpleNamespace

    from rest_framework.test import APIRequestFactory, force_authenticate

    from modules.identity.infrastructure.django.models import User
    from modules.reporting.views import RecoveryView

    monkeypatch.setattr("modules.reporting.views.connection", SimpleNamespace(vendor="sqlite"))
    request = APIRequestFactory().get("/api/v1/tenants/synthetic/dashboard/recovery/")
    force_authenticate(request, user=User())
    response = RecoveryView.as_view()(request, tenant_id="synthetic")
    assert response.status_code == 503
    assert response.data == {"code": "reporting_unavailable"}
