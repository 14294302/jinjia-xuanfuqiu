from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass(slots=True)
class Quote:
    name: str
    price: float
    open: float
    high: float
    low: float
    prev_settlement: float
    bid: float
    ask: float
    volume: float
    open_interest: float
    quote_time: datetime
    source: str
    fetched_at: datetime

    @property
    def change(self) -> float:
        if not self.prev_settlement:
            return 0.0
        return self.price - self.prev_settlement

    @property
    def change_pct(self) -> float:
        if not self.prev_settlement:
            return 0.0
        return self.change / self.prev_settlement * 100.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "price": self.price,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "prev_settlement": self.prev_settlement,
            "bid": self.bid,
            "ask": self.ask,
            "volume": self.volume,
            "open_interest": self.open_interest,
            "quote_time": self.quote_time.isoformat(),
            "source": self.source,
            "fetched_at": self.fetched_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Quote":
        return cls(
            name=str(data["name"]),
            price=float(data["price"]),
            open=float(data.get("open", 0.0)),
            high=float(data.get("high", 0.0)),
            low=float(data.get("low", 0.0)),
            prev_settlement=float(data.get("prev_settlement", 0.0)),
            bid=float(data.get("bid", 0.0)),
            ask=float(data.get("ask", 0.0)),
            volume=float(data.get("volume", 0.0)),
            open_interest=float(data.get("open_interest", 0.0)),
            quote_time=datetime.fromisoformat(data["quote_time"]),
            source=str(data.get("source", "sina")),
            fetched_at=datetime.fromisoformat(data["fetched_at"]),
        )


@dataclass(slots=True)
class Bar:
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    open_interest: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "open_interest": self.open_interest,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Bar":
        return cls(
            ts=datetime.fromisoformat(data["ts"]),
            open=float(data["open"]),
            high=float(data["high"]),
            low=float(data["low"]),
            close=float(data["close"]),
            volume=float(data.get("volume", 0.0)),
            open_interest=float(data.get("open_interest", 0.0)),
        )


@dataclass(slots=True)
class DailyBar:
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    open_interest: float = 0.0
    settlement: float = 0.0

    @property
    def day(self) -> date:
        return self.ts.date()

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "open_interest": self.open_interest,
            "settlement": self.settlement,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DailyBar":
        return cls(
            ts=datetime.fromisoformat(data["ts"]),
            open=float(data["open"]),
            high=float(data["high"]),
            low=float(data["low"]),
            close=float(data["close"]),
            volume=float(data.get("volume", 0.0)),
            open_interest=float(data.get("open_interest", 0.0)),
            settlement=float(data.get("settlement", 0.0)),
        )


@dataclass(slots=True)
class StrategyMeta:
    key: str
    name: str
    school: str
    description: str
    rule: str
    color: str


@dataclass(slots=True)
class Signal:
    """一根已完成K线上，某个流派给出的信号及其执行结果。"""

    strategy_key: str
    bar_ts: datetime
    bias: str  # BUY / SELL / HOLD —— 策略原始倾向
    action: str  # BUY / SELL / HOLD —— 实际执行（受限时仍为 HOLD）
    grams: int
    price: float
    reason: str
    executed: bool = False
    block_reason: str | None = None
    trade_day: date | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_key": self.strategy_key,
            "bar_ts": self.bar_ts.isoformat(),
            "bias": self.bias,
            "action": self.action,
            "grams": self.grams,
            "price": self.price,
            "reason": self.reason,
            "executed": self.executed,
            "block_reason": self.block_reason,
            "trade_day": self.trade_day.isoformat() if self.trade_day else None,
        }


@dataclass(slots=True)
class Trade:
    trade_id: int
    strategy_key: str
    ts: datetime
    trade_day: date
    side: str  # BUY / SELL
    grams: int
    price: float
    fee: float
    cash_after: float
    position_after: int
    avg_cost_before: float
    avg_cost_after: float
    realized_pnl: float
    total_return_pct: float
    reason: str

    @property
    def amount(self) -> float:
        return self.price * self.grams

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_id": self.trade_id,
            "strategy_key": self.strategy_key,
            "ts": self.ts.isoformat(),
            "trade_day": self.trade_day.isoformat(),
            "side": self.side,
            "grams": self.grams,
            "price": self.price,
            "fee": self.fee,
            "cash_after": self.cash_after,
            "position_after": self.position_after,
            "avg_cost_before": self.avg_cost_before,
            "avg_cost_after": self.avg_cost_after,
            "realized_pnl": self.realized_pnl,
            "total_return_pct": self.total_return_pct,
            "reason": self.reason,
        }


@dataclass(slots=True)
class EquityPoint:
    ts: datetime
    equity: float
    price: float
    return_pct: float


@dataclass(slots=True)
class IntradayPoint:
    """当日金价记录点：10秒实时采样或5分钟K线回补。"""

    ts: datetime
    price: float
    quote_time: datetime | None = None
    source: str = "quote"

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts.isoformat(),
            "price": self.price,
            "quote_time": self.quote_time.isoformat() if self.quote_time else "",
            "source": self.source,
        }


@dataclass(slots=True)
class StrategyState:
    meta: StrategyMeta
    cash: float
    position: int
    avg_cost: float
    initial_capital: float
    realized_pnl: float = 0.0
    total_fees: float = 0.0
    trades: list[Trade] = field(default_factory=list)
    signals: list[Signal] = field(default_factory=list)
    equity_curve: list[EquityPoint] = field(default_factory=list)
    last_signal: Signal | None = None
    daily_counts: dict[date, int] = field(default_factory=dict)
    last_processed_ts: datetime | None = None
    position_opened_ts: datetime | None = None
    position_high: float = 0.0
    _next_trade_id: int = 1

    def mark_equity(self, price: float) -> float:
        return self.cash + self.position * price

    def total_return_pct(self, price: float) -> float:
        if self.initial_capital <= 0:
            return 0.0
        return (self.mark_equity(price) / self.initial_capital - 1.0) * 100.0

    def trades_today(self, trade_day: date) -> int:
        return self.daily_counts.get(trade_day, 0)

    def last_trade(self) -> Trade | None:
        return self.trades[-1] if self.trades else None

    def last_trade_today(self, trade_day: date) -> Trade | None:
        for trade in reversed(self.trades):
            if trade.trade_day == trade_day:
                return trade
        return None
