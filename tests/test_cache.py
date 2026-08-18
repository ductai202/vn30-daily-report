from datetime import UTC, datetime, timedelta
from pathlib import Path

from vn30_report.cache import SnapshotCache
from vn30_report.models import FundamentalSnapshot, NewsItem


def test_cache_round_trip_strips_daily_market_context(tmp_path: Path) -> None:
    snapshot = FundamentalSnapshot(
        "FPT",
        "FPT Corporation",
        "non_financial",
        "2026-Q2",
        {"roe": 0.25},
        latest_price=105.0,
        price_change_percent=0.05,
        news=(NewsItem("Tin mới"),),
    )
    fetched_at = datetime(2026, 8, 18, 8, 0, tzinfo=UTC)
    cache = SnapshotCache(tmp_path / "fundamentals.json")

    cache.save(snapshot, fetched_at=fetched_at)
    cached = cache.load("FPT", now=fetched_at + timedelta(days=2), max_age_days=14)

    assert cached is not None
    assert cached.age_days == 2
    assert cached.snapshot.latest_price is None
    assert cached.snapshot.news == ()
    assert "cache 2 ngày tuổi" in cached.snapshot.warnings[-1]


def test_cache_rejects_snapshot_older_than_max_age(tmp_path: Path) -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    fetched_at = datetime(2026, 7, 1, tzinfo=UTC)
    cache = SnapshotCache(tmp_path / "fundamentals.json")
    cache.save(snapshot, fetched_at=fetched_at)

    cached = cache.load(
        "FPT",
        now=fetched_at + timedelta(days=15),
        max_age_days=14,
    )

    assert cached is None
