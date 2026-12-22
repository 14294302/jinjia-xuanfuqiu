from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .models import EquityPoint, StrategyState


@dataclass(slots=True)
class Inception:
    """本轮投资大师账本的统一起点。"""

    ts: datetime
    price: float


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    tmp.replace(path)


def _daily_records(account: StrategyState) -> list[dict[str, Any]]:
    """把权益曲线按自然日收敛成收盘权益和当日收益率。"""
    by_day: dict[date, EquityPoint] = {}
    for point in account.equity_curve:
        by_day[point.ts.date()] = point
    records: list[dict[str, Any]] = []
    previous_equity = account.initial_capital
    for day in sorted(by_day):
        point = by_day[day]
        equity = point.equity
        day_return = (
            (equity / previous_equity - 1.0) * 100.0 if previous_equity > 0 else 0.0
        )
        trades = sum(1 for trade in account.trades if trade.ts.date() == day)
        records.append(
            {
                "day": day.isoformat(),
                "ts": point.ts.isoformat(),
                "equity": round(equity, 4),
                "price": round(point.price, 4),
                "return_pct": round((equity / account.initial_capital - 1.0) * 100.0, 4)
                if account.initial_capital > 0
                else 0.0,
                "day_return_pct": round(day_return, 4),
                "day_pnl": round(equity - previous_equity, 4),
                "baseline_equity": round(previous_equity, 4),
                "trades": trades,
            }
        )
        previous_equity = equity
    return records


class MasterMemory:
    """四位投资大师的共享起点与各自账本。

    K线和成交历史通过同一份本地行情归档重放，重启不重置；
    这里再把每位大师的逐日权益、交易和最近决策落盘，便于直接查看记忆内容。
    """

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.inception_path = self.directory / "inception.json"
        self.daily_path = self.directory / "daily_returns.json"
        self.masters_dir = self.directory / "masters"
        self.masters_dir.mkdir(parents=True, exist_ok=True)

    def load_inception(self) -> Inception | None:
        if not self.inception_path.exists():
            return None
        try:
            data = json.loads(self.inception_path.read_text(encoding="utf-8"))
            ts = datetime.fromisoformat(str(data["inception_ts"]))
            price = float(data["inception_price"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if price <= 0:
            return None
        return Inception(ts=ts, price=price)

    def bootstrap(self, *, ts: datetime, price: float, config: dict[str, Any]) -> Inception:
        existing = self.load_inception()
        if existing is not None:
            return existing
        if price <= 0:
            raise ValueError("记忆起点价格必须大于0")
        inception = Inception(ts=ts.replace(microsecond=0), price=float(price))
        _atomic_write_json(
            self.inception_path,
            {
                "version": 1,
                "symbol": str(config.get("symbol", "")),
                "display_name": str(config.get("display_name", "")),
                "inception_ts": inception.ts.isoformat(),
                "inception_price": inception.price,
                "initial_cash_g": float(config.get("initial_cash_g", 10.0)),
                "initial_position_g": float(config.get("initial_position_g", 0.0)),
                "initial_capital": (
                    float(config.get("initial_cash_g", 10.0))
                    + float(config.get("initial_position_g", 0.0))
                )
                * inception.price,
            },
        )
        return inception

    def sync(self, engine, *, saved_at: datetime | None = None) -> None:
        """把每位大师的当日/逐日表现和最近决策写入 data/masters/。"""
        now = saved_at or datetime.now()
        daily_payload: dict[str, Any] = {
            "version": 1,
            "saved_at": now.isoformat(),
            "inception_ts": engine.account_start_ts.isoformat(),
            "inception_price": engine.start_price,
            "accounts": {},
        }
        for key, account in engine.accounts.items():
            records = _daily_records(account)
            if account.equity_curve:
                last_point = account.equity_curve[-1]
                equity = last_point.equity
                price = last_point.price
            else:
                equity = account.initial_capital
                price = engine.start_price
            payload = {
                "version": 1,
                "key": key,
                "name": account.meta.name,
                "school": account.meta.school,
                "saved_at": now.isoformat(),
                "inception": {
                    "ts": engine.account_start_ts.isoformat(),
                    "price": engine.start_price,
                },
                "initial_capital": account.initial_capital,
                "summary": {
                    "cash": round(account.cash, 4),
                    "position": account.position,
                    "avg_cost": round(account.avg_cost, 4),
                    "equity": round(equity, 4),
                    "price": round(price, 4),
                    "return_pct": round(account.total_return_pct(price), 4),
                    "realized_pnl": round(account.realized_pnl, 4),
                    "total_fees": round(account.total_fees, 4),
                },
                "daily": records,
                "trades": [trade.to_dict() for trade in account.trades],
                "recent_decisions": [
                    signal.to_dict() for signal in account.signals[-120:]
                ],
            }
            _atomic_write_json(self.masters_dir / f"{key}.json", payload)
            daily_payload["accounts"][key] = {
                "name": account.meta.name,
                "daily": records,
            }
        _atomic_write_json(self.daily_path, daily_payload)
