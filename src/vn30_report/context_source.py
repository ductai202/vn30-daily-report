import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit
from xml.etree import ElementTree

import requests

from vn30_report.models import ContextItem, DailyContext

GOOGLE_NEWS_SEARCH_URL = "https://news.google.com/rss/search"
MAX_RESPONSE_BYTES = 1_000_000


@dataclass(frozen=True)
class ContextFeed:
    name: str
    url: str
    kind: str
    topic: str


@dataclass(frozen=True)
class ContextQuery:
    query: str
    topic: str


def _text(element: ElementTree.Element, name: str) -> str:
    child = element.find(name)
    return child.text.strip() if child is not None and child.text else ""


def _summary(element: ElementTree.Element) -> str | None:
    raw = _text(element, "description")
    if not raw:
        return None
    text = re.sub(r"<[^>]+>", " ", unescape(raw))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:500] or None


def _published_at(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _canonical_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, "", ""))


def _normalized_title(title: str) -> str:
    normalized = unicodedata.normalize("NFKD", title).lower()
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", normalized).strip()


def _deduplicate(items: list[ContextItem]) -> tuple[ContextItem, ...]:
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    unique: list[ContextItem] = []
    for item in items:
        canonical_url = _canonical_url(item.url)
        normalized_title = _normalized_title(item.title)
        if canonical_url in seen_urls or normalized_title in seen_titles:
            continue
        seen_urls.add(canonical_url)
        seen_titles.add(normalized_title)
        unique.append(item)
    unique.sort(key=lambda item: item.published_at, reverse=True)
    return tuple(unique)


class CompositeContextCollector:
    def __init__(self, sources: tuple[Any, ...]) -> None:
        self.sources = sources

    def collect(self, *, companies: tuple[tuple[str, str], ...]) -> DailyContext:
        items: list[ContextItem] = []
        errors: list[str] = []
        for source in self.sources:
            try:
                if hasattr(source, "collect_context"):
                    result = source.collect_context(companies=companies)
                else:
                    result = source.collect(companies=companies)
            except Exception as exc:
                errors.append(f"{type(source).__name__}: {type(exc).__name__}: {exc}")
                continue
            items.extend(result.items)
            errors.extend(result.errors)
        return DailyContext(_deduplicate(items), tuple(errors))


class RssContextCollector:
    def __init__(
        self,
        *,
        feeds: tuple[ContextFeed, ...],
        macro_queries: tuple[ContextQuery, ...] = (),
        sectors_by_topic: dict[str, tuple[str, ...]] | None = None,
        requester: Any = requests.get,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        timeout_seconds: float = 8,
        lookback_hours: int = 48,
        max_items_per_source: int = 10,
        company_search_enabled: bool = False,
    ) -> None:
        self.feeds = feeds
        self.macro_queries = macro_queries
        self.sectors_by_topic = sectors_by_topic or {}
        self.requester = requester
        self.now = now
        self.timeout_seconds = timeout_seconds
        self.lookback_hours = lookback_hours
        self.max_items_per_source = max_items_per_source
        self.company_search_enabled = company_search_enabled

    def _company_feed(self, symbol: str, company_name: str) -> ContextFeed:
        query = f'"{symbol}" "{company_name}" chứng khoán'
        params = {"q": query, "hl": "vi", "gl": "VN", "ceid": "VN:vi"}
        url = f"{GOOGLE_NEWS_SEARCH_URL}?{urlencode(params)}"
        return ContextFeed(f"Google News {symbol}", url, "company", "company")

    def _macro_feed(self, query: ContextQuery) -> ContextFeed:
        params = {"q": query.query, "hl": "vi", "gl": "VN", "ceid": "VN:vi"}
        url = f"{GOOGLE_NEWS_SEARCH_URL}?{urlencode(params)}"
        return ContextFeed(f"Google macro {query.topic}", url, "macro", query.topic)

    def _fetch(self, feed: ContextFeed, symbols: tuple[str, ...]) -> list[ContextItem]:
        response = self.requester(
            feed.url,
            headers={"User-Agent": "vn30-daily-report/1.0"},
            timeout=(self.timeout_seconds, self.timeout_seconds),
        )
        response.raise_for_status()
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise ValueError("RSS response exceeds 1 MB")
        root = ElementTree.fromstring(response.content)
        cutoff = self.now() - timedelta(hours=self.lookback_hours)
        items: list[ContextItem] = []
        for entry in root.findall(".//item"):
            title = _text(entry, "title")
            url = _text(entry, "link")
            published_at = _published_at(_text(entry, "pubDate"))
            source = _text(entry, "source") or feed.name
            if not title or not url or published_at is None or published_at < cutoff:
                continue
            items.append(
                ContextItem(
                    title=title,
                    source=source,
                    url=url,
                    published_at=published_at,
                    retrieved_at=self.now(),
                    kind=feed.kind,
                    topic=feed.topic,
                    symbols=symbols,
                    relevant_sectors=self.sectors_by_topic.get(feed.topic, ()),
                    summary=_summary(entry),
                )
            )
            if len(items) >= self.max_items_per_source:
                break
        return items

    def collect(self, *, companies: tuple[tuple[str, str], ...]) -> DailyContext:
        requests_to_make = [(feed, ()) for feed in self.feeds]
        requests_to_make.extend((self._macro_feed(query), ()) for query in self.macro_queries)
        if self.company_search_enabled:
            requests_to_make.extend(
                (self._company_feed(symbol, company_name), (symbol,))
                for symbol, company_name in companies
            )

        collected: list[ContextItem] = []
        errors: list[str] = []
        for feed, symbols in requests_to_make:
            try:
                collected.extend(self._fetch(feed, symbols))
            except Exception as exc:
                errors.append(f"{feed.name}: {type(exc).__name__}: {exc}")

        return DailyContext(_deduplicate(collected), tuple(errors))
