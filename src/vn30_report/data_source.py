import re
from dataclasses import dataclass, replace
from typing import Any

import pandas as pd

from vn30_report.models import CompanyType, FundamentalSnapshot, NewsItem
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


@dataclass(frozen=True)
class DataCollection:
    snapshots: tuple[FundamentalSnapshot, ...]
    errors: tuple[str, ...]


def _period_key(period: str) -> tuple[int, int]:
    match = re.search(r"(\d{4})(?:-Q(\d))?", str(period))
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
    return [
        (period, float(row[period]))
        for period in _periods(frame)
        if pd.notna(row[period])
    ]


def _latest(frame: pd.DataFrame, *aliases: str) -> float | None:
    values = _series(frame, aliases)
    return values[-1][1] if values else None


def _growth(frame: pd.DataFrame, *aliases: str) -> float | None:
    values = _series(frame, aliases)
    if not values:
        return None
    latest_period, latest_value = values[-1]
    match = re.fullmatch(r"(\d{4})(-Q\d)?", latest_period)
    if not match:
        return None
    prior_period = f"{int(match.group(1)) - 1}{match.group(2) or ''}"
    prior_value = next((value for period, value in values if period == prior_period), None)
    if prior_value in (None, 0):
        return None
    return latest_value / prior_value - 1.0


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator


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
                    str(row[date_column])
                    if date_column and pd.notna(row[date_column])
                    else None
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

    metrics: dict[str, float | None] = {
        "revenue_growth": _growth(income, "revenue", "operating_income", "net_revenue"),
        "profit_growth": _growth(income, "net_profit", "net_profit_after_tax"),
        "roe": _percentage_points(_latest(ratios, "roe")),
        "net_margin": _percentage_points(
            _latest(ratios, "net_margin", "net_profit_margin")
        )
        or _ratio(net_profit, revenue),
        "operating_cash_flow_to_profit": _ratio(operating_cash_flow, net_profit),
        "debt_to_equity": _latest(ratios, "debt_to_equity", "debt_equity")
        or _ratio(liabilities, equity),
        "current_ratio": _latest(ratios, "current_ratio")
        or _ratio(current_assets, current_liabilities),
        "pe": _latest(ratios, "pe_ratio", "p_e"),
        "pb": _latest(ratios, "pb_ratio", "p_b"),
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
    warnings = (f"Thiếu chỉ số: {', '.join(missing)}",) if missing else ()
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
    ) -> None:
        use_production_clients = reference is None and fundamental is None
        if reference is None or fundamental is None:
            from vnstock import Fundamental, Reference

            reference = reference or Reference()
            fundamental = fundamental or Fundamental()
        if market is None and use_production_clients:
            from vnstock import Market

            market = Market()
        self.reference = reference
        self.fundamental = fundamental
        self.market = market
        self.fallback_symbols = fallback_symbols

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
                frames[report_name] = pd.DataFrame(columns=["item_id"])
                report_errors.append(f"{report_name}: {type(exc).__name__}: {exc}")

        price_history: pd.DataFrame | None = None
        if self.market is not None:
            try:
                price_history = self.market.equity(symbol).ohlcv(count=2)
            except Exception as exc:
                report_errors.append(f"price_history: {type(exc).__name__}: {exc}")

        news: pd.DataFrame | None = None
        try:
            news = self.reference.company(symbol).news()
        except (AttributeError, TypeError):
            pass
        except Exception as exc:
            report_errors.append(f"news: {type(exc).__name__}: {exc}")

        snapshot = build_snapshot(
            symbol=symbol,
            company_name=company_name,
            company_type="bank" if symbol in BANK_SYMBOLS else "non_financial",
            ratios=frames["ratios"],
            income=frames["income_statement"],
            balance=frames["balance_sheet"],
            cash_flow=frames["cash_flow"],
            price_history=price_history,
            news=news,
        )
        return replace(snapshot, warnings=snapshot.warnings + tuple(report_errors))

    def collect(self) -> DataCollection:
        snapshots: list[FundamentalSnapshot] = []
        errors: list[str] = []
        try:
            members = self._members()
            if not members:
                raise ValueError("index returned no members")
        except Exception as exc:
            errors.append(f"VN30: {type(exc).__name__}: {exc}")
            members = [(symbol.upper(), symbol.upper()) for symbol in self.fallback_symbols]

        for symbol, company_name in members:
            try:
                snapshots.append(self._snapshot(symbol, company_name))
            except Exception as exc:
                errors.append(f"{symbol}: {type(exc).__name__}: {exc}")
        return DataCollection(tuple(snapshots), tuple(errors))