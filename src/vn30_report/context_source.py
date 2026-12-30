import re
import time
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

from vn30_report.models import ContextItem, DailyContext, SourceTier

GOOGLE_NEWS_SEARCH_URL = "https://news.google.com/rss/search"
MAX_RESPONSE_BYTES = 1_000_000
OFFICIAL_DOMAINS = ("sbv.gov.vn", "nso.gov.vn", "gso.gov.vn", "hsx.vn", "ssc.gov.vn")
OFFICIAL_SOURCE_TERMS = (
    "ngân hàng nhà nước",
    "cơ quan thống kê",
    "tổng cục thống kê",
    "sở giao dịch chứng khoán",
    "ủy ban chứng khoán",
)
ESTABLISHED_MEDIA_TERMS = (
    "vnexpress",
    "vietnamplus",
    "báo đầu tư",
    "thời báo ngân hàng",
    "báo chính phủ",
)
EXCLUDED_CONTEXT_TERMS = (
    "vietlott",
    "xổ số",
    "trúng thưởng",
    "robot hình người",
    "rác nhựa",
    "sao việt",
)
FINANCIAL_TERMS = (
    "chứng khoán",
    "lãi suất",
    "tín dụng",
    "tỷ giá",
    "cpi",
    "gdp",
    "fdi",
    "xuất khẩu",
    "nhập khẩu",
    "đầu tư công",
    "thuế",
    "doanh nghiệp",
    "ngân hàng",
    "bất động sản",
    "dầu",
    "vàng",
    "thép",
    "thanh khoản",
    "khối ngoại",
)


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


def _source_tier(source: str, url: str, kind: str) -> SourceTier:
    haystack = f"{source} {url}".lower()
    if any(term in haystack for term in OFFICIAL_DOMAINS + OFFICIAL_SOURCE_TERMS):
        return "official"
    if kind == "company":
        return "company"
    if any(term in haystack for term in ESTABLISHED_MEDIA_TERMS):
        return "established_media"
    return "aggregator"


def _relevance(title: str, summary: str | None, tier: SourceTier, kind: str) -> float:
    haystack = f"{title} {summary or ''}".lower()
    if kind != "company" and any(term in haystack for term in EXCLUDED_CONTEXT_TERMS):
        return -1.0
    matches = sum(term in haystack for term in FINANCIAL_TERMS)
    tier_bonus = {"official": 3.0, "company": 2.5, "established_media": 1.5}.get(
        tier, 0.5
    )
    return tier_bonus + min(matches, 4) * 0.75


def _item_rank(item: ContextItem) -> tuple[float, datetime]:
    return (item.relevance_score, item.published_at)


def _deduplicate(items: list[ContextItem]) -> tuple[ContextItem, ...]:
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    unique: list[ContextItem] = []
    for item in sorted(items, key=_item_rank, reverse=True):
        canonical_url = _canonical_url(item.url)
        normalized_title = _normalized_title(item.title)
        if canonical_url in seen_urls or normalized_title in seen_titles:
            continue
        seen_urls.add(canonical_url)
        seen_titles.add(normalized_title)
        unique.append(item)
    unique.sort(key=_item_rank, reverse=True)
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
        max_total_items: int = 12,
        google_news_delay_seconds: float = 1.2,
        sleeper: Callable[[float], None] = time.sleep,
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
        self.max_total_items = max_total_items
        self.google_news_delay_seconds = google_news_delay_seconds
        self._sleeper = sleeper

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
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/124 Safari/537.36"
                ),
                "Accept": "application/rss+xml,application/xml,text/xml,*/*",
            },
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
            summary = _summary(entry)
            source_tier = _source_tier(source, url, feed.kind)
            relevance_score = _relevance(title, summary, source_tier, feed.kind)
            if relevance_score < 0:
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
                    summary=summary,
                    source_tier=source_tier,
                    relevance_score=relevance_score,
                    importance=(
                        "high"
                        if relevance_score >= 4
                        else "medium"
                        if relevance_score >= 2
                        else "low"
                    ),
                    confidence="high" if source_tier in {"official", "company"} else "medium",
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
        google_news_blocked = False
        google_news_requests = 0
        for feed, symbols in requests_to_make:
            is_google_news = feed.url.startswith(GOOGLE_NEWS_SEARCH_URL)
            if is_google_news and google_news_blocked:
                continue
            if is_google_news and google_news_requests > 0 and self.google_news_delay_seconds > 0:
                self._sleeper(self.google_news_delay_seconds)
            if is_google_news:
                google_news_requests += 1
            try:
                collected.extend(self._fetch(feed, symbols))
            except Exception as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if is_google_news and (status == 429 or "429" in str(exc)):
                    google_news_blocked = True
                    errors.append(
                        "Google News tạm giới hạn tần suất (HTTP 429) — "
                        "đã bỏ qua các truy vấn tin bổ sung."
                    )
                    continue
                errors.append(f"{feed.name}: {type(exc).__name__}: {exc}")

        unique = _deduplicate(collected)
        macro_items = [item for item in unique if item.kind == "macro"][: self.max_total_items]
        company_items: list[ContextItem] = []
        for symbol, _company_name in companies:
            symbol_items = [item for item in unique if symbol in item.symbols][:2]
            company_items.extend(
                item for item in symbol_items if item not in company_items
            )
        return DailyContext(tuple(macro_items + company_items), tuple(errors))
