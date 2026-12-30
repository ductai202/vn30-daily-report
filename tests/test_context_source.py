from datetime import UTC, datetime

import requests

from vn30_report.context_source import (
    CompositeContextCollector,
    ContextFeed,
    ContextQuery,
    RssContextCollector,
)
from vn30_report.models import ContextItem, DailyContext

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item>
    <title>{title}</title>
    <link>{link}</link>
    <pubDate>Mon, 18 Aug 2026 01:00:00 GMT</pubDate>
    <source>{publisher}</source>
  </item>
</channel></rss>"""


class Response:
    def __init__(self, text: str) -> None:
        self.text = text
        self.content = text.encode()
        self.status_code = 200

    def raise_for_status(self) -> None:
        return None


def test_context_collector_deduplicates_macro_items_and_keeps_sources() -> None:
    def requester(url, **_kwargs):
        publisher = "VnExpress" if "direct" in url else "Google News"
        return Response(
            RSS.format(
                title="Lãi suất điều hành ổn định",
                link="https://example.com/rates",
                publisher=publisher,
            )
        )

    collector = RssContextCollector(
        feeds=(
            ContextFeed("VnExpress Kinh doanh", "https://direct/rss", "macro", "rates"),
            ContextFeed("Google macro", "https://google/rss", "macro", "rates"),
        ),
        requester=requester,
        now=lambda: datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
        lookback_hours=48,
    )

    context = collector.collect(companies=())

    assert len(context.items) == 1
    assert context.items[0].source == "VnExpress"
    assert context.items[0].url == "https://example.com/rates"
    assert not context.errors


def test_context_collector_keeps_partial_results_when_one_feed_times_out() -> None:
    def requester(url, **_kwargs):
        if "broken" in url:
            raise requests.ConnectTimeout("feed timed out")
        return Response(
            RSS.format(
                title="FDI tăng trong tháng",
                link="https://example.com/fdi",
                publisher="Nguồn tốt",
            )
        )

    collector = RssContextCollector(
        feeds=(
            ContextFeed("Broken", "https://broken/rss", "macro", "fdi"),
            ContextFeed("Healthy", "https://healthy/rss", "macro", "fdi"),
        ),
        requester=requester,
        now=lambda: datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
    )

    context = collector.collect(companies=())

    assert [item.title for item in context.items] == ["FDI tăng trong tháng"]
    assert context.errors[0].startswith("Broken: ConnectTimeout")


def test_context_collector_queries_company_news_only_for_selected_symbols() -> None:
    requested_urls: list[str] = []

    def requester(url, **_kwargs):
        requested_urls.append(url)
        return Response(
            RSS.format(
                title="FPT ký hợp đồng mới",
                link="https://example.com/fpt-contract",
                publisher="Báo Kinh tế",
            )
        )

    collector = RssContextCollector(
        feeds=(),
        requester=requester,
        now=lambda: datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
        company_search_enabled=True,
    )

    context = collector.collect(companies=(("FPT", "FPT Corporation"),))

    assert len(requested_urls) == 1
    assert "FPT" in requested_urls[0]
    assert context.items[0].symbols == ("FPT",)


def test_context_collector_maps_macro_query_to_relevant_sectors() -> None:
    requested_urls: list[str] = []

    def requester(url, **_kwargs):
        requested_urls.append(url)
        return Response(
            RSS.format(
                title="Ngân hàng Nhà nước giữ ổn định lãi suất",
                link="https://example.com/rates-policy",
                publisher="Báo Chính phủ",
            )
        )

    collector = RssContextCollector(
        feeds=(),
        macro_queries=(ContextQuery("lãi suất tín dụng Việt Nam", "monetary"),),
        sectors_by_topic={"monetary": ("banking", "real_estate")},
        requester=requester,
        now=lambda: datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
    )

    context = collector.collect(companies=())

    assert "l%C3%A3i+su%E1%BA%A5t" in requested_urls[0]
    assert context.items[0].relevant_sectors == ("banking", "real_estate")


def test_composite_context_merges_sources_and_deduplicates() -> None:
    item = ContextItem(
        "FPT ký hợp đồng mới",
        "Nguồn A",
        "https://example.com/fpt",
        datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
        datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
        "company",
        "company",
        symbols=("FPT",),
    )

    class External:
        def collect(self, *, companies):
            assert companies == (("FPT", "FPT"),)
            return DailyContext((item,), ("external partial error",))

    class Kbs:
        def collect_context(self, *, companies):
            assert companies == (("FPT", "FPT"),)
            return DailyContext((item,), ())

    context = CompositeContextCollector((External(), Kbs())).collect(companies=(("FPT", "FPT"),))

    assert context.items == (item,)
    assert context.errors == ("external partial error",)


def test_context_collector_filters_irrelevant_lottery_news() -> None:
    def requester(_url, **_kwargs):
        return Response(
            RSS.format(
                title="Người chơi trúng Vietlott hơn 1.000 lần",
                link="https://example.com/lottery",
                publisher="Báo tổng hợp",
            )
        )

    collector = RssContextCollector(
        feeds=(ContextFeed("Feed", "https://feed/rss", "macro", "economy"),),
        requester=requester,
        now=lambda: datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
    )

    assert collector.collect(companies=()).items == ()


def test_context_collector_prioritizes_official_sources() -> None:
    def requester(url, **_kwargs):
        if "official" in url:
            publisher = "Ngân hàng Nhà nước Việt Nam"
            link = "https://sbv.gov.vn/rates"
        else:
            publisher = "Nguồn tổng hợp"
            link = "https://example.com/rates"
        return Response(
            RSS.format(
                title=f"{publisher} cập nhật lãi suất",
                link=link,
                publisher=publisher,
            )
        )

    collector = RssContextCollector(
        feeds=(
            ContextFeed("Tổng hợp", "https://media/rss", "macro", "monetary"),
            ContextFeed("Chính thức", "https://official/rss", "macro", "monetary"),
        ),
        requester=requester,
        now=lambda: datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
    )

    context = collector.collect(companies=())

    assert context.items[0].source_tier == "official"
    assert context.items[0].source == "Ngân hàng Nhà nước Việt Nam"


def test_context_collector_stops_google_news_requests_after_429() -> None:
    calls: list[str] = []
    delays: list[float] = []

    def requester(url, **_kwargs):
        calls.append(url)
        response = requests.Response()
        response.status_code = 429
        response.url = url
        raise requests.HTTPError("429 Client Error: Too Many Requests", response=response)

    collector = RssContextCollector(
        feeds=(),
        requester=requester,
        now=lambda: datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
        company_search_enabled=True,
        google_news_delay_seconds=1.0,
        sleeper=delays.append,
    )

    context = collector.collect(companies=(("MBB", "MBB"), ("SSB", "SSB"), ("GAS", "GAS")))

    assert len(calls) == 1
    assert delays == []
    assert len(context.errors) == 1
    assert "429" in context.errors[0]
