import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd

from vn30_report.cache import SnapshotCache
from vn30_report.market_fallback import (
    collect_fallback_market,
    enrich_snapshots_with_ssi,
)
from vn30_report.models import (
    CompanyType,
    ContextItem,
    DailyContext,
    FundamentalSnapshot,
    MarketIndexSnapshot,
    MarketSnapshot,
    NewsItem,
)
from vn30_report.resilience import (
    SourceHealth,
    SourceUnavailableError,
    is_connection_failure,
)
from vn30_report.scoring import required_metric_names

METADATA_COLUMNS = {"item", "item_en", "item_id", "unit", "levels", "row_number"}
BANK_SYMBOLS = {
    "ACB",
    "BID",
    "CTG",
    "HDB",
    "LPB",
    "MBB",
    "SHB",
    "SSB",
    "STB",
    "TCB",
    "VCB",
    "VIB",
    "VPB",
}
SECURITIES_SYMBOLS = {"SSI"}
INSURANCE_SYMBOLS = {"BVH"}
MISSING_METRIC_MESSAGES = {
    "revenue_growth": "tăng trưởng doanh thu YoY (chưa có kỳ cùng quý năm trước)",
    "profit_growth": "tăng trưởng lợi nhuận YoY (chưa có kỳ cùng quý năm trước)",
    "operating_cash_flow_to_profit": "dòng tiền HĐKD / lợi nhuận (nguồn chưa đủ dữ liệu)",
    "current_ratio": "thanh toán hiện hành (nguồn chưa đủ dữ liệu)",
    "net_interest_margin": "NIM",
    "non_performing_loan_ratio": "tỷ lệ nợ xấu",
    "loan_loss_reserve_ratio": "tỷ lệ bao phủ nợ xấu",
    "roe": "ROE",
    "net_margin": "biên lợi nhuận ròng",
    "debt_to_equity": "nợ / vốn chủ",
    "pe": "P/E",
    "pb": "P/B",
}


@dataclass(frozen=True)
class DataCollection:
    snapshots: tuple[FundamentalSnapshot, ...]
    errors: tuple[str, ...]
    market: MarketSnapshot | None = None


def _period_key(period: str) -> tuple[int, int]:
    match = re.search(r"(\d{4})(?:[- ]?Q(\d))?", str(period), re.IGNORECASE)
    if not match:
        return (0, 0)
    return (int(match.group(1)), int(match.group(2) or 4))


def _periods(frame: pd.DataFrame) -> list[str]:
    periods = list(frame.attrs.get("periods", []))
    if not periods:
        periods = [str(column) for column in frame.columns if column not in METADATA_COLUMNS]
    return sorted((period for period in periods if period in frame.columns), key=_period_key)


def _series(frame: pd.DataFrame, aliases: tuple[str, ...]) -> list[tuple[str, float]]:
    if frame.empty or "item_id" not in frame.columns:
        return []
    rows = frame[frame["item_id"].isin(aliases)]
    if rows.empty:
        return []
    row = rows.iloc[0]
    return [(period, float(row[period])) for period in _periods(frame) if pd.notna(row[period])]


def _latest(frame: pd.DataFrame, *aliases: str) -> float | None:
    values = _series(frame, aliases)
    return values[-1][1] if values else None


def _growth(frame: pd.DataFrame, *aliases: str) -> float | None:
    values = _series(frame, aliases)
    if not values:
        return None
    latest_period, latest_value = values[-1]
    match = re.fullmatch(r"(\d{4})(?:[- ]?Q(\d))?", latest_period, re.IGNORECASE)
    if not match:
        return None
    year, quarter = int(match.group(1)), match.group(2)
    prior_periods = {
        f"{year - 1}{separator}{'Q' + quarter if quarter else ''}".rstrip()
        for separator in ("", "-", " ")
    }
    prior_value = next(
        (value for period, value in values if str(period).strip() in prior_periods), None
    )
    if prior_value in (None, 0):
        return None
    return latest_value / prior_value - 1.0


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator


def _positive_value(value: float | None) -> float | None:
    """Treat zero/negative valuation multiples as unavailable, not cheap."""
    return value if value is not None and value > 0 else None


def _percentage_points(value: float | None) -> float | None:
    if value is None:
        return None
    return value / 100.0


def _market_context(price_history: pd.DataFrame | None) -> tuple[float | None, float | None]:
    if price_history is None or price_history.empty or "close" not in price_history.columns:
        return None, None
    history = price_history.copy()
    if "time" in history.columns:
        history = history.sort_values("time")
    closes = pd.to_numeric(history["close"], errors="coerce").dropna()
    if closes.empty:
        return None, None
    latest = float(closes.iloc[-1])
    change = _ratio(latest, float(closes.iloc[-2])) - 1.0 if len(closes) >= 2 else None
    return latest, change


def _index_snapshot(symbol: str, history: pd.DataFrame | None) -> MarketIndexSnapshot | None:
    if history is None or history.empty or "close" not in history.columns:
        return None
    frame = history.copy()
    if "time" in frame.columns:
        frame = frame.sort_values("time")
    closes = pd.to_numeric(frame["close"], errors="coerce")
    valid_closes = closes.dropna()
    if valid_closes.empty:
        return None
    close = float(valid_closes.iloc[-1])
    previous = float(valid_closes.iloc[-2]) if len(valid_closes) >= 2 else None
    change = close / previous - 1.0 if previous not in (None, 0) else None
    turnover_column = next(
        (
            column
            for column in ("value", "turnover", "trading_value", "total_value")
            if column in frame.columns
        ),
        None,
    )
    turnover = None
    average_turnover = None
    if turnover_column:
        values = pd.to_numeric(frame[turnover_column], errors="coerce").dropna()
        if not values.empty:
            turnover = float(values.iloc[-1])
            average_turnover = float(values.tail(20).mean())
    return MarketIndexSnapshot(symbol, close, change, turnover, average_turnover)


def _company_type(symbol: str) -> CompanyType:
    if symbol in BANK_SYMBOLS:
        return "bank"
    if symbol in SECURITIES_SYMBOLS:
        return "securities"
    if symbol in INSURANCE_SYMBOLS:
        return "insurance"
    return "non_financial"


def _news_items(news: pd.DataFrame | None, limit: int = 2) -> tuple[NewsItem, ...]:
    if news is None or news.empty:
        return ()
    title_column = next(
        (
            column
            for column in ("title", "headline", "news_title", "name")
            if column in news.columns
        ),
        None,
    )
    if title_column is None:
        return ()
    date_column = next(
        (
            column
            for column in ("publish_date", "published_at", "date", "time")
            if column in news.columns
        ),
        None,
    )
    url_column = next(
        (column for column in ("url", "link", "news_url") if column in news.columns),
        None,
    )
    rows = news.copy()
    if date_column:
        rows = rows.sort_values(date_column, ascending=False)
    items: list[NewsItem] = []
    for _, row in rows.iterrows():
        if pd.isna(row[title_column]):
            continue
        items.append(
            NewsItem(
                title=str(row[title_column]),
                published_at=(
                    str(row[date_column]) if date_column and pd.notna(row[date_column]) else None
                ),
                url=str(row[url_column]) if url_column and pd.notna(row[url_column]) else None,
            )
        )
        if len(items) == limit:
            break
    return tuple(items)


def build_snapshot(
    *,
    symbol: str,
    company_name: str,
    company_type: CompanyType,
    ratios: pd.DataFrame,
    income: pd.DataFrame,
    balance: pd.DataFrame,
    cash_flow: pd.DataFrame,
    price_history: pd.DataFrame | None = None,
    news: pd.DataFrame | None = None,
) -> FundamentalSnapshot:
    revenue = _latest(income, "revenue", "operating_income", "net_revenue")
    net_profit = _latest(income, "net_profit", "net_profit_after_tax")
    operating_cash_flow = _latest(
        cash_flow, "operating_cash_flow", "net_cash_flows_from_operating_activities"
    )
    liabilities = _latest(balance, "total_liabilities", "liabilities")
    equity = _latest(balance, "equity", "owners_equity")
    current_assets = _latest(balance, "current_assets", "short_term_assets")
    current_liabilities = _latest(balance, "current_liabilities", "short_term_liabilities")

    revenue_growth = _growth(income, "revenue", "operating_income", "net_revenue")
    if revenue_growth is None:
        revenue_growth = _percentage_points(_latest(ratios, "revenue_growth_yoy"))
    profit_growth = _growth(income, "net_profit", "net_profit_after_tax")
    if profit_growth is None:
        profit_growth = _percentage_points(_latest(ratios, "profit_growth_yoy"))

    metrics: dict[str, float | None] = {
        "revenue_growth": revenue_growth,
        "profit_growth": profit_growth,
        "roe": _percentage_points(_latest(ratios, "roe")),
        "net_margin": _percentage_points(_latest(ratios, "net_margin", "net_profit_margin"))
        or _ratio(net_profit, revenue),
        "operating_cash_flow_to_profit": _ratio(operating_cash_flow, net_profit),
        "debt_to_equity": _latest(ratios, "debt_to_equity", "debt_equity")
        or _ratio(liabilities, equity),
        "current_ratio": _latest(ratios, "current_ratio")
        or _ratio(current_assets, current_liabilities),
        "pe": _positive_value(_latest(ratios, "pe_ratio", "p_e")),
        "pb": _positive_value(_latest(ratios, "pb_ratio", "p_b")),
    }

    if company_type == "bank":
        metrics.update(
            {
                "net_interest_margin": _percentage_points(
                    _latest(ratios, "net_interest_margin", "net_interest_margin_nim", "nim")
                ),
                "non_performing_loan_ratio": _percentage_points(
                    _latest(ratios, "non_performing_loan_ratio", "bad_debt_ratio", "npl")
                ),
                "loan_loss_reserve_ratio": _percentage_points(
                    _latest(
                        ratios,
                        "loan_loss_reserve_ratio",
                        "provision_coverage_ratio",
                        "llr",
                    )
                ),
            }
        )

    all_periods = _periods(income) or _periods(ratios)
    as_of = all_periods[-1] if all_periods else "unknown"
    missing = tuple(
        name for name in required_metric_names(company_type) if metrics.get(name) is None
    )
    warnings = (
        "Chất lượng dữ liệu: thiếu "
        + "; ".join(MISSING_METRIC_MESSAGES.get(name, name) for name in missing),
    ) if missing else ()
    latest_price, price_change_percent = _market_context(price_history)
    return FundamentalSnapshot(
        symbol=symbol.upper(),
        company_name=company_name,
        company_type=company_type,
        as_of=as_of,
        metrics=metrics,
        warnings=warnings,
        latest_price=latest_price,
        price_change_percent=price_change_percent,
        news=_news_items(news),
    )


class VnstockDataSource:
    def __init__(
        self,
        *,
        reference: Any | None = None,
        fundamental: Any | None = None,
        market: Any | None = None,
        fallback_symbols: tuple[str, ...] = (),
        health_probe: Callable[[], SourceHealth] | None = None,
        cache: SnapshotCache | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        cache_max_age_days: int = 14,
        fallback_market_collector: Callable[..., Any] | None = None,
    ) -> None:
        use_production_clients = reference is None and fundamental is None
        if reference is None or fundamental is None:
            from vn30_report.kbs_client import KbsFundamental, KbsReference

            reference = reference or KbsReference()
            fundamental = fundamental or KbsFundamental()
        if market is None and use_production_clients:
            from vn30_report.kbs_client import KbsMarket

            market = KbsMarket()
        self.reference = reference
        self.fundamental = fundamental
        self.market = market
        self.fallback_symbols = fallback_symbols
        self.health_probe = health_probe
        self.cache = cache
        self.now = now
        self.cache_max_age_days = cache_max_age_days
        self._fallback_market_collector = (
            fallback_market_collector
            if fallback_market_collector is not None
            else (collect_fallback_market if use_production_clients else None)
        )
        self._circuit_open = False

    def _cached_snapshots(self, symbols: tuple[str, ...]) -> tuple[FundamentalSnapshot, ...]:
        if self.cache is None:
            return ()
        snapshots = []
        for symbol in symbols:
            cached = self.cache.load(
                symbol,
                now=self.now(),
                max_age_days=self.cache_max_age_days,
            )
            if cached is not None:
                snapshots.append(cached.snapshot)
        return tuple(snapshots)

    def _members(self) -> list[tuple[str, str]]:
        frame = self.reference.index.members(symbol="VN30")
        if frame.empty:
            return []
        if isinstance(frame, pd.Series):
            frame = frame.rename(frame.name or "symbol").to_frame()
        symbol_column = next(
            (column for column in ("symbol", "ticker", "code") if column in frame.columns),
            None,
        )
        if symbol_column is None:
            raise ValueError("VN30 member response has no symbol column")
        name_column = next(
            (
                column
                for column in ("organ_name", "company_name", "name")
                if column in frame.columns
            ),
            None,
        )
        return [
            (
                str(row[symbol_column]).upper(),
                str(row[name_column])
                if name_column and pd.notna(row[name_column])
                else str(row[symbol_column]),
            )
            for _, row in frame.iterrows()
        ]

    def _snapshot(self, symbol: str, company_name: str) -> FundamentalSnapshot:
        equity = self.fundamental.equity(symbol)
        frames: dict[str, pd.DataFrame] = {}
        report_errors: list[str] = []
        for report_name in ("ratios", "income_statement", "balance_sheet", "cash_flow"):
            try:
                frames[report_name] = getattr(equity, report_name)(period="quarter")
            except Exception as exc:
                if is_connection_failure(exc):
                    raise SourceUnavailableError(
                        f"{report_name}: {type(exc).__name__}: {exc}"
                    ) from exc
                frames[report_name] = pd.DataFrame(columns=["item_id"])
                report_errors.append(f"{report_name}: {type(exc).__name__}: {exc}")

        price_history: pd.DataFrame | None = None
        if self.market is not None:
            try:
                price_history = self.market.equity(symbol).ohlcv(count=2)
            except Exception as exc:
                if is_connection_failure(exc):
                    raise SourceUnavailableError(
                        f"price_history: {type(exc).__name__}: {exc}"
                    ) from exc
                report_errors.append(f"price_history: {type(exc).__name__}: {exc}")

        snapshot = build_snapshot(
            symbol=symbol,
            company_name=company_name,
            company_type=_company_type(symbol),
            ratios=frames["ratios"],
            income=frames["income_statement"],
            balance=frames["balance_sheet"],
            cash_flow=frames["cash_flow"],
            price_history=price_history,
        )
        return replace(snapshot, warnings=snapshot.warnings + tuple(report_errors))

    def _collect_market_snapshot(
        self,
        snapshots: tuple[FundamentalSnapshot, ...],
    ) -> MarketSnapshot | None:
        if self.market is None or not hasattr(self.market, "index"):
            return None
        indices: list[MarketIndexSnapshot] = []
        warnings: list[str] = []
        as_of = self.now().date().isoformat()
        for symbol in ("VNINDEX", "VN30"):
            try:
                history = self.market.index(symbol).ohlcv(count=21)
                index = _index_snapshot(symbol, history)
                if index is not None:
                    indices.append(index)
                if history is not None and not history.empty and "time" in history.columns:
                    as_of = str(history.sort_values("time")["time"].iloc[-1])
            except Exception as exc:
                warnings.append(f"{symbol}: {type(exc).__name__}: {exc}")

        changes = [
            snapshot.price_change_percent
            for snapshot in snapshots
            if snapshot.price_change_percent is not None
        ]
        if not indices and not changes:
            return None
        return MarketSnapshot(
            as_of=as_of,
            indices=tuple(indices),
            advancers=sum(change > 0 for change in changes),
            decliners=sum(change < 0 for change in changes),
            unchanged=sum(change == 0 for change in changes),
            warnings=tuple(warnings),
        )

    def collect_context(
        self,
        *,
        companies: tuple[tuple[str, str], ...],
    ) -> DailyContext:
        if self._circuit_open:
            return DailyContext(errors=("KBS corporate context skipped: circuit open",))
        items: list[ContextItem] = []
        errors: list[str] = []
        cutoff = self.now() - timedelta(days=7)
        for symbol, _company_name in companies:
            company = self.reference.company(symbol)
            for method_name in ("news", "events", "insider_trading"):
                try:
                    frame = getattr(company, method_name)()
                except Exception as exc:
                    if is_connection_failure(exc):
                        self._circuit_open = True
                        errors.append(f"KBS {symbol} {method_name}: {type(exc).__name__}: {exc}")
                        return DailyContext(tuple(items), tuple(errors))
                    errors.append(f"KBS {symbol} {method_name}: {type(exc).__name__}: {exc}")
                    continue
                items.extend(
                    self._context_items_from_frame(
                        frame,
                        symbol=symbol,
                        topic=method_name,
                        cutoff=cutoff,
                    )
                )
        items.sort(key=lambda item: item.published_at, reverse=True)
        return DailyContext(tuple(items), tuple(errors))

    def _context_items_from_frame(
        self,
        frame: pd.DataFrame,
        *,
        symbol: str,
        topic: str,
        cutoff: datetime,
    ) -> list[ContextItem]:
        if frame.empty:
            return []
        title_column = next(
            (
                column
                for column in ("title", "event_name", "headline", "name", "content")
                if column in frame.columns
            ),
            None,
        )
        date_column = next(
            (
                column
                for column in ("publish_date", "date", "time", "event_date")
                if column in frame.columns
            ),
            None,
        )
        if title_column is None or date_column is None:
            return []
        url_column = next(
            (column for column in ("url", "link", "news_url") if column in frame.columns),
            None,
        )
        items = []
        for _, row in frame.iterrows():
            try:
                published_at = pd.to_datetime(row[date_column], utc=True).to_pydatetime()
            except (TypeError, ValueError):
                continue
            if published_at < cutoff or pd.isna(row[title_column]):
                continue
            url = (
                str(row[url_column])
                if url_column and pd.notna(row[url_column])
                else "https://www.kbsec.com.vn/"
            )
            items.append(
                ContextItem(
                    title=str(row[title_column]),
                    source="KBS",
                    url=url,
                    published_at=published_at,
                    retrieved_at=self.now(),
                    kind="company",
                    topic=topic,
                    symbols=(symbol,),
                    source_tier="company",
                    relevance_score=4.0,
                    importance="high" if topic == "events" else "medium",
                    confidence="high",
                )
            )
        return items

    def collect(self) -> DataCollection:
        snapshots: list[FundamentalSnapshot] = []
        errors: list[str] = []
        if self.health_probe is not None:
            health = self.health_probe()
            if not health.available:
                self._circuit_open = True
                cached = self._cached_snapshots(self.fallback_symbols)
                errors = [f"{health.source} unavailable: {health.detail}"]
                if cached:
                    errors.append(f"Dùng {len(cached)}/{len(self.fallback_symbols)} mã từ cache")
                market_snapshot: MarketSnapshot | None = None
                if self._fallback_market_collector is not None:
                    quotes, market_snapshot, fb_errors = self._fallback_market_collector(
                        now=self.now()
                    )
                    if quotes:
                        cached = enrich_snapshots_with_ssi(cached, quotes)
                    errors.extend(fb_errors)
                return DataCollection(cached, tuple(errors), market_snapshot)
        try:
            members = self._members()
            if not members:
                raise ValueError("index returned no members")
        except Exception as exc:
            errors.append(f"VN30: {type(exc).__name__}: {exc}")
            members = [(symbol.upper(), symbol.upper()) for symbol in self.fallback_symbols]

        for member_index, (symbol, company_name) in enumerate(members):
            try:
                snapshot = self._snapshot(symbol, company_name)
                snapshots.append(snapshot)
                if self.cache is not None and any(
                    value is not None for value in snapshot.metrics.values()
                ):
                    self.cache.save(snapshot, fetched_at=self.now())
            except SourceUnavailableError as exc:
                self._circuit_open = True
                remaining_symbols = tuple(item[0] for item in members[member_index:])
                cached = self._cached_snapshots(remaining_symbols)
                snapshots.extend(cached)
                errors.append(f"KBS unavailable during {symbol}: {exc}")
                if cached:
                    errors.append(
                        f"Dùng {len(cached)}/{len(remaining_symbols)} mã còn lại từ cache"
                    )
                break
            except Exception as exc:
                errors.append(f"{symbol}: {type(exc).__name__}: {exc}")
        snapshot_tuple = tuple(snapshots)
        market_snapshot = self._collect_market_snapshot(snapshot_tuple)
        if market_snapshot is None and self._fallback_market_collector is not None:
            quotes, market_snapshot, fb_errors = self._fallback_market_collector(now=self.now())
            if quotes:
                snapshot_tuple = enrich_snapshots_with_ssi(snapshot_tuple, quotes)
            errors.extend(fb_errors)
        return DataCollection(snapshot_tuple, tuple(errors), market_snapshot)
