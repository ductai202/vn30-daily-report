from dataclasses import dataclass
from typing import Literal

from vn30_report.models import FundamentalSnapshot, MetricScore, ScoreResult


@dataclass(frozen=True)
class MetricRule:
    weight: float
    weak: float
    strong: float
    direction: Literal["higher", "lower"] = "higher"


NON_FINANCIAL_RULES = {
    "revenue_growth": MetricRule(15, 0.0, 0.15),
    "profit_growth": MetricRule(15, 0.0, 0.20),
    "roe": MetricRule(12, 0.08, 0.22),
    "net_margin": MetricRule(8, 0.04, 0.15),
    "operating_cash_flow_to_profit": MetricRule(10, 0.5, 1.0),
    "debt_to_equity": MetricRule(10, 2.0, 0.5, "lower"),
    "current_ratio": MetricRule(10, 0.8, 1.5),
    "pe": MetricRule(12, 30.0, 12.0, "lower"),
    "pb": MetricRule(8, 5.0, 1.5, "lower"),
}

BANK_RULES = {
    "revenue_growth": MetricRule(10, 0.0, 0.15),
    "profit_growth": MetricRule(20, 0.0, 0.20),
    "roe": MetricRule(20, 0.08, 0.20),
    "net_interest_margin": MetricRule(15, 0.025, 0.045),
    "non_performing_loan_ratio": MetricRule(15, 0.03, 0.01, "lower"),
    "loan_loss_reserve_ratio": MetricRule(10, 0.8, 1.5),
    "pe": MetricRule(5, 18.0, 8.0, "lower"),
    "pb": MetricRule(5, 3.0, 1.0, "lower"),
}


def required_metric_names(company_type: str) -> tuple[str, ...]:
    rules = BANK_RULES if company_type == "bank" else NON_FINANCIAL_RULES
    return tuple(rules)


def _metric_score(value: float, rule: MetricRule) -> float:
    if rule.direction == "higher":
        position = (value - rule.weak) / (rule.strong - rule.weak)
    else:
        position = (rule.weak - value) / (rule.weak - rule.strong)
    return min(100.0, max(0.0, position * 100.0))


def score_snapshot(snapshot: FundamentalSnapshot) -> ScoreResult:
    rules = BANK_RULES if snapshot.company_type == "bank" else NON_FINANCIAL_RULES
    available: list[MetricScore] = []

    for name, rule in rules.items():
        value = snapshot.metrics.get(name)
        if value is None:
            continue
        available.append(MetricScore(name, value, _metric_score(value, rule), rule.weight))

    available_weight = sum(metric.weight for metric in available)
    # Score quality among metrics we actually have; coverage remains a separate
    # gate so missing data cannot silently turn into a good candidate.
    total_score = (
        sum(metric.score * metric.weight for metric in available) / available_weight
        if available_weight
        else 0.0
    )
    coverage = available_weight / 100.0
    return ScoreResult(snapshot, round(total_score, 1), round(coverage, 2), tuple(available))


def select_candidates(
    results: list[ScoreResult],
    *,
    minimum_score: float = 60.0,
    minimum_coverage: float = 0.7,
    limit: int = 5,
) -> list[ScoreResult]:
    eligible = [
        result
        for result in results
        if result.total_score >= minimum_score and result.coverage >= minimum_coverage
    ]
    return sorted(eligible, key=lambda result: result.total_score, reverse=True)[:limit]
