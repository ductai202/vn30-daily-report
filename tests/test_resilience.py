import requests

from vn30_report.resilience import KbsHealthProbe, is_connection_failure


def test_kbs_probe_uses_one_bounded_request_with_user_agent() -> None:
    calls: list[dict] = []

    class Response:
        status_code = 200

    def requester(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return Response()

    health = KbsHealthProbe(requester=requester, timeout_seconds=5).check()

    assert health.available
    assert len(calls) == 1
    assert calls[0]["timeout"] == (5, 5)
    assert calls[0]["headers"]["User-Agent"]


def test_kbs_probe_classifies_connect_timeout_without_retry() -> None:
    calls = 0

    def requester(_url, **_kwargs):
        nonlocal calls
        calls += 1
        raise requests.ConnectTimeout("KBS timed out")

    health = KbsHealthProbe(requester=requester, timeout_seconds=3).check()

    assert not health.available
    assert "ConnectTimeout" in health.detail
    assert calls == 1


def test_source_failure_classifier_opens_for_rate_limit_but_not_404() -> None:
    assert is_connection_failure(ConnectionError("Failed to fetch data: 429 - Too Many Requests"))
    assert is_connection_failure(ConnectionError("Failed to fetch data: 403 - Forbidden"))
    assert not is_connection_failure(ConnectionError("Failed to fetch data: 404 - Not Found"))
