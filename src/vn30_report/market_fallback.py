"""Live market fallback using public SSI and DNSE endpoints.

Both endpoints respond directly from GitHub Actions (Azure) runners where KBS
often times out, providing fresh VN30 prices, company names, index moves, and
market breadth alongside cached fundamental statements.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import requests

from vn30_report.models import FundamentalSnapshot, MarketIndexSnapshot, MarketSnapshot

SSI_VN30_URL = "https://iboard-query.ssi.com.vn/stock/group/VN30"
DNSE_INDEX_OHLC_URL = "https://services.entrade.com.vn/chart-api/v2/ohlcs/index"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/124 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
}
DEFAULT_TIMEOUT = (5.0, 12.0)


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fetch_ssi_vn30_quotes(
    *,
    requester: Any = requests.get,
    timeout: tuple[float, float] = DEFAULT_TIMEOUT,
) -> dict[str, dict[str, Any]]:
    """Fetch live VN30 board rows keyed by uppercase ticker."""
    response = requester(SSI_VN30_URL, headers=DEFAULT_HEADERS, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    rows = payload.get("data") or []
    quotes: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("stockSymbol") or "").upper().strip()
        if not symbol:
            continue
        price = _to_float(row.get("matchedPrice")) or _to_float(row.get("refPrice"))
        pct = _to_float(row.get("priceChangePercent"))
        change = _to_float(row.get("priceChange"))
        name = str(row.get("companyNameVi") or "").strip() or None
        quotes[symbol] = {
            "price": price,
            "change_percent": pct / 100.0 if pct is not None else None,
            "price_change": change,
            "company_name": name,
        }
    return quotes


def fetch_dnse_index_snapshot(
    symbol: str,
    *,
    requester: Any = requests.get,
    timeout: tuple[float, float] = DEFAULT_TIMEOUT,
    now: datetime | None = None,
) -> tuple[MarketIndexSnapshot | None, str | None]:
    """Fetch latest close and daily change for an index from DNSE."""
    current = now or datetime.now(UTC)
    start = current - timedelta(days=20)
    response = requester(
        DNSE_INDEX_OHLC_URL,
        params={
            "from": int(start.timestamp()),
            "to": int(current.timestamp()),
            "symbol": symbol.upper(),
            "resolution": "1D",
        },
        headers=DEFAULT_HEADERS,
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    closes = [_to_float(value) for value in (payload.get("c") or [])]
    closes = [value for value in closes if value is not None]
    if not closes:
        return None, None
    latest = closes[-1]
    previous = closes[-2] if len(closes) >= 2 else None
    change = latest / previous - 1.0 if previous not in (None, 0) else None
    timestamps = payload.get("t") or []
    as_of = None
    if timestamps:
        try:
            as_of = datetime.fromtimestamp(int(timestamps[-1]), tz=UTC).date().isoformat()
        except (TypeError, ValueError):
            as_of = None
    return MarketIndexSnapshot(symbol.upper(), latest, change, None, None), as_of


def enrich_snapshots_with_ssi(
    snapshots: tuple[FundamentalSnapshot, ...],
    quotes: dict[str, dict[str, Any]],
) -> tuple[FundamentalSnapshot, ...]:
    """Overlay live SSI price, daily change, and Vietnamese company name."""
    enriched: list[FundamentalSnapshot] = []
    for snapshot in snapshots:
        quote = quotes.get(snapshot.symbol.upper())
        if not quote:
            enriched.append(snapshot)
            continue
        updates: dict[str, Any] = {}
        if quote.get("price") is not None:
            updates["latest_price"] = quote["price"]
        if quote.get("change_percent") is not None:
            updates["price_change_percent"] = quote["change_percent"]
        if quote.get("company_name") and (
            not snapshot.company_name or snapshot.company_name == snapshot.symbol
        ):
            updates["company_name"] = quote["company_name"]
        enriched.append(replace(snapshot, **updates) if updates else snapshot)
    return tuple(enriched)


def collect_fallback_market(
    *,
    requester: Any = requests.get,
    timeout: tuple[float, float] = DEFAULT_TIMEOUT,
    now: datetime | None = None,
) -> tuple[dict[str, dict[str, Any]], MarketSnapshot | None, tuple[str, ...]]:
    """Collect live VN30 quotes (SSI) and index snapshots (DNSE)."""
    errors: list[str] = []
    quotes: dict[str, dict[str, Any]] = {}
    try:
        quotes = fetch_ssi_vn30_quotes(requester=requester, timeout=timeout)
    except Exception as exc:
        errors.append(f"SSI VN30 fallback: {type(exc).__name__}: {exc}")

    indices: list[MarketIndexSnapshot] = []
    as_of = (now or datetime.now(UTC)).date().isoformat()
    for index_symbol in ("VNINDEX", "VN30"):
        try:
            snap, idx_date = fetch_dnse_index_snapshot(
                index_symbol, requester=requester, timeout=timeout, now=now
            )
            if snap is not None:
                indices.append(snap)
            if idx_date:
                as_of = idx_date
        except Exception as exc:
            errors.append(f"DNSE {index_symbol} fallback: {type(exc).__name__}: {exc}")

    changes = [
        q["price_change"] if q.get("price_change") is not None else q.get("change_percent")
        for q in quotes.values()
    ]
    valid_changes = [value for value in changes if value is not None]
    if not indices and not valid_changes:
        return quotes, None, tuple(errors)

    market = MarketSnapshot(
        as_of=as_of,
        indices=tuple(indices),
        advancers=sum(value > 0 for value in valid_changes) if valid_changes else None,
        decliners=sum(value < 0 for value in valid_changes) if valid_changes else None,
        unchanged=sum(value == 0 for value in valid_changes) if valid_changes else None,
        source="DNSE + SSI",
    )
    return quotes, market, tuple(errors)
