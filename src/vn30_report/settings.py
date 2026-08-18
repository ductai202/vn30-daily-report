import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ReportSettings:
    minimum_score: float
    minimum_coverage: float
    limit: int
    gemini_model: str
    fallback_symbols: tuple[str, ...]


def load_settings(path: Path) -> ReportSettings:
    with path.open("rb") as config_file:
        report = tomllib.load(config_file)["report"]
    settings = ReportSettings(
        minimum_score=float(report["minimum_score"]),
        minimum_coverage=float(report["minimum_coverage"]),
        limit=int(report["limit"]),
        gemini_model=str(report["gemini_model"]),
        fallback_symbols=tuple(str(symbol).upper() for symbol in report["fallback_symbols"]),
    )
    if not 0 <= settings.minimum_score <= 100:
        raise ValueError("minimum_score must be between 0 and 100")
    if not 0 <= settings.minimum_coverage <= 1:
        raise ValueError("minimum_coverage must be between 0 and 1")
    if settings.limit < 1:
        raise ValueError("limit must be positive")
    return settings