from __future__ import annotations

import csv
import time
from datetime import date, datetime
from pathlib import Path

from .models import Bar, IntradayPoint, Quote

CSV_HEADER = ("timestamp", "price", "quote_time", "source")


class IntradayRecorder:
    """按自然日记录金价：10 秒一次报价采样，启动时用当日5分钟K线回补。"""

    def __init__(self, directory: Path, symbol: str = "AU0", sample_seconds: float = 10.0):
        self.directory = Path(directory)
        self.symbol = symbol
        self.sample_seconds = sample_seconds
        self._day: date | None = None
        self._points: list[IntradayPoint] = []
        self._seen: set[datetime] = set()
        self._version = 0
        self._last_sample: float | None = None
        self._csv_path: Path | None = None
        self._csv_started = False
        self._last_error: str | None = None

    @property
    def points(self) -> tuple[IntradayPoint, ...]:
        return tuple(self._points)

    @property
    def version(self) -> int:
        return self._version

    @property
    def day(self) -> date | None:
        return self._day

    @property
    def csv_path(self) -> Path | None:
        return self._csv_path

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def update(
        self,
        *,
        now: datetime,
        quote: Quote | None,
        bars: list[Bar] | None,
        monotonic_value: float | None = None,
    ) -> bool:
        """采样/回补；返回是否有新点写入。"""
        changed = False
        day = now.date()
        if self._day != day:
            self._switch_day(day)
        if bars:
            changed = self._backfill_bars(now, bars) or changed
        if quote is not None and quote.price > 0:
            current = time.monotonic() if monotonic_value is None else monotonic_value
            if self._last_sample is None or current - self._last_sample >= self.sample_seconds:
                self._last_sample = current
                point = IntradayPoint(
                    ts=now.replace(microsecond=0),
                    price=quote.price,
                    quote_time=quote.quote_time,
                    source="quote",
                )
                changed = self._add(point) or changed
        return changed

    def _switch_day(self, day: date) -> None:
        self._day = day
        self._points = []
        self._seen = set()
        self._last_sample = None
        self.directory.mkdir(parents=True, exist_ok=True)
        self._csv_path = self.directory / f"{self.symbol}_{day.isoformat()}.csv"
        self._csv_started = self._csv_path.exists()
        if self._csv_started:
            self._load_csv(self._csv_path)
        self._version += 1

    def _load_csv(self, path: Path) -> None:
        try:
            with path.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    try:
                        ts = datetime.fromisoformat(row["timestamp"])
                        price = float(row["price"])
                        quote_time_raw = (row.get("quote_time") or "").strip()
                        quote_time = datetime.fromisoformat(quote_time_raw) if quote_time_raw else None
                        point = IntradayPoint(
                            ts=ts,
                            price=price,
                            quote_time=quote_time,
                            source=row.get("source") or "quote",
                        )
                    except (KeyError, TypeError, ValueError):
                        continue
                    if point.ts in self._seen or point.price <= 0:
                        continue
                    self._points.append(point)
                    self._seen.add(point.ts)
            self._points.sort(key=lambda point: point.ts)
        except OSError as exc:
            self._last_error = f"读取今日金价记录失败: {exc}"

    def _backfill_bars(self, now: datetime, bars: list[Bar]) -> bool:
        changed = False
        day = now.date()
        for bar in bars[-400:]:
            if bar.ts.date() != day or bar.ts > now:
                continue
            if bar.close <= 0:
                continue
            point = IntradayPoint(ts=bar.ts, price=bar.close, source="5m")
            changed = self._add(point) or changed
        return changed

    def _add(self, point: IntradayPoint) -> bool:
        if point.ts in self._seen:
            return False
        self._points.append(point)
        self._seen.add(point.ts)
        self._version += 1
        self._append_csv(point)
        return True

    def _append_csv(self, point: IntradayPoint) -> None:
        if self._csv_path is None:
            return
        try:
            with self._csv_path.open("a", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                if not self._csv_started:
                    writer.writerow(CSV_HEADER)
                    self._csv_started = True
                writer.writerow(
                    [
                        point.ts.isoformat(timespec="seconds"),
                        f"{point.price:.4f}",
                        point.quote_time.isoformat(timespec="seconds") if point.quote_time else "",
                        point.source,
                    ]
                )
        except OSError as exc:
            self._last_error = f"写入今日金价记录失败: {exc}"
