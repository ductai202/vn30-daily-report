import json
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from vn30_report.models import FundamentalSnapshot

CACHE_VERSION = 1


@dataclass(frozen=True)
class CachedSnapshot:
    snapshot: FundamentalSnapshot
    fetched_at: datetime
    age_days: int


class SnapshotCache:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict:
        if not self.path.exists():
            return {"version": CACHE_VERSION, "snapshots": {}}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"version": CACHE_VERSION, "snapshots": {}}
        if payload.get("version") != CACHE_VERSION:
            return {"version": CACHE_VERSION, "snapshots": {}}
        return payload

    def save(self, snapshot: FundamentalSnapshot, *, fetched_at: datetime) -> None:
        payload = self._read()
        payload["snapshots"][snapshot.symbol] = {
            "fetched_at": fetched_at.isoformat(),
            "snapshot": {
                "symbol": snapshot.symbol,
                "company_name": snapshot.company_name,
                "company_type": snapshot.company_type,
                "as_of": snapshot.as_of,
                "metrics": snapshot.metrics,
                "source": snapshot.source,
                "warnings": [
                    warning for warning in snapshot.warnings if warning.startswith("Thiếu chỉ số:")
                ],
            },
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        temporary_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary_path.replace(self.path)

    def load(
        self,
        symbol: str,
        *,
        now: datetime,
        max_age_days: int,
    ) -> CachedSnapshot | None:
        entry = self._read()["snapshots"].get(symbol.upper())
        if entry is None:
            return None
        try:
            fetched_at = datetime.fromisoformat(entry["fetched_at"])
            age_days = max(0, (now - fetched_at).days)
            if age_days > max_age_days:
                return None
            data = entry["snapshot"]
            snapshot = FundamentalSnapshot(
                symbol=data["symbol"],
                company_name=data["company_name"],
                company_type=data["company_type"],
                as_of=data["as_of"],
                metrics=data["metrics"],
                source=data.get("source", "vnstock"),
                warnings=tuple(data.get("warnings", [])),
            )
        except (KeyError, TypeError, ValueError):
            return None
        cache_note = (
            "Dữ liệu tài chính từ bản lưu trong ngày"
            if age_days == 0
            else f"Dữ liệu tài chính từ cache {age_days} ngày tuổi"
        )
        snapshot = replace(
            snapshot,
            warnings=snapshot.warnings + (cache_note,),
        )
        return CachedSnapshot(snapshot, fetched_at, age_days)
