import re
from dataclasses import dataclass, replace
from typing import Any

import pandas as pd

from vn30_report.models import CompanyType, FundamentalSnapshot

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
    if len(values) < 2 or values[-2][1] == 0:
        return None
    return values[-1][1] / values[-2][1] - 1.0


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator


def _percentage(value: float | None) -> float | None:
    if value is None:
        return None
    return value / 100.0 if abs(value) > 1.5 else value


def build_snapshot(
    *,
    symbol: str,
    company_name: str,
    company_type: CompanyType,
    ratios: pd.DataFrame,
    income: pd.DataFrame,
    balance: pd.DataFrame,
    cash_flow: pd.DataFrame,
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
        "roe": _percentage(_latest(ratios, "roe")),
        "net_margin": _percentage(_latest(ratios, "net_margin", "net_profit_margin"))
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
                "net_interest_margin": _percentage(
                    _latest(ratios, "net_interest_margin", "net_interest_margin_nim", "nim")
                ),
                "non_performing_loan_ratio": _percentage(
                    _latest(ratios, "non_performing_loan_ratio", "bad_debt_ratio", "npl")
                ),
                "loan_loss_reserve_ratio": _percentage(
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
    missing = tuple(name for name, value in metrics.items() if value is None)
    warnings = (f"Missing metrics: {', '.join(missing)}",) if missing else ()
    return FundamentalSnapshot(
        symbol=symbol.upper(),
        company_name=company_name,
        company_type=company_type,
        as_of=as_of,
        metrics=metrics,
        warnings=warnings,
    )


class VnstockDataSource:
    def __init__(
        self,
        *,
        reference: Any | None = None,
        fundamental: Any | None = None,
        fallback_symbols: tuple[str, ...] = (),
    ) -> None:
        if reference is None or fundamental is None:
            from vnstock import Fundamental, Reference

            reference = reference or Reference()
            fundamental = fundamental or Fundamental()
        self.reference = reference
        self.fundamental = fundamental
        self.fallback_symbols = fallback_symbols

    def _members(self) -> list[tuple[str, str]]:
        frame = self.reference.index.members(symbol="VN30")
        if frame.empty:
            return []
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

        snapshot = build_snapshot(
            symbol=symbol,
            company_name=company_name,
            company_type="bank" if symbol in BANK_SYMBOLS else "non_financial",
            ratios=frames["ratios"],
            income=frames["income_statement"],
            balance=frames["balance_sheet"],
            cash_flow=frames["cash_flow"],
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