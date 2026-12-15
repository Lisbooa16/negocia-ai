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
