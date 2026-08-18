from dataclasses import dataclass
from typing import Any

import requests

KBS_VN30_URL = "https://kbbuddywts.kbsec.com.vn/iis-server/investment/index/30/stocks"


@dataclass(frozen=True)
class SourceHealth:
    source: str
    available: bool
    detail: str


class SourceUnavailableError(RuntimeError):
    pass


def is_connection_failure(error: BaseException) -> bool:
    current: BaseException | None = error
    messages: list[str] = []
    while current is not None:
        messages.append(f"{type(current).__name__}: {current}".lower())
        current = current.__cause__ or current.__context__
    text = " ".join(messages)
    return any(
        marker in text
        for marker in (
            "connecttimeout",
            "connectiontimeout",
            "connect timeout",
            "connection timed out",
            "max retries exceeded",
            "name resolution",
            "connection refused",
            "429 - too many requests",
            "403 - forbidden",
            "rate limit",
        )
    )


class KbsHealthProbe:
    def __init__(
        self,
        *,
        requester: Any = requests.get,
        timeout_seconds: float = 5,
        url: str = KBS_VN30_URL,
    ) -> None:
        self.requester = requester
        self.timeout_seconds = timeout_seconds
        self.url = url

    def check(self) -> SourceHealth:
        try:
            response = self.requester(
                self.url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 Chrome/124 Safari/537.36"
                    ),
                    "Accept": "application/json,text/plain,*/*",
                },
                timeout=(self.timeout_seconds, self.timeout_seconds),
            )
        except requests.RequestException as exc:
            return SourceHealth("KBS", False, f"{type(exc).__name__}: {exc}")

        if response.status_code != 200:
            return SourceHealth("KBS", False, f"HTTP {response.status_code}")
        return SourceHealth("KBS", True, "HTTP 200")
