from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from .market import in_trading_window, trade_day_for
from .models import (
    Bar,
    DailyBar,
    EquityPoint,
    Signal,
    StrategyState,
    Trade,
)
from .strategies import (
    BUY,
    HOLD,
    SELL,
    STRATEGY_METAS,
    Features,
    StrategyContext,
    evaluate_strategy,
)


class EngineError(RuntimeError):
    pass


@dataclass(slots=True)
class BarUpdate:
    new_bars: int = 0
    new_trades: int = 0


class TradingEngine:
    """五个流派各自独立的人民币模拟账户与历史回放引擎。"""

    def __init__(
        self,
        *,
        config: dict[str, Any],
        bars: list[Bar],
        daily: list[DailyBar],
        now: datetime | None = None,
        inception_ts: datetime | None = None,
        inception_price: float | None = None,
    ):
        if len(bars) < 2:
            raise EngineError("历史K线不足，至少需要2根5分钟K线")
        self.config = dict(config)
        self.bars = sorted(bars, key=lambda bar: bar.ts)
        self.daily = sorted(daily, key=lambda bar: bar.ts)
        self.fee_rate = float(config["sell_fee_rate"])
        self.trade_grams = int(config["trade_grams"])
        raw_order_grams = config.get("order_grams", [self.trade_grams])
        try:
            self.order_grams = tuple(sorted({int(value) for value in raw_order_grams}))
        except (TypeError, ValueError) as exc:
            raise EngineError("单笔克数配置必须是正整数列表") from exc
        if not self.order_grams or any(value <= 0 for value in self.order_grams):
            raise EngineError("单笔克数必须大于0")
        self.max_position_g = int(config["max_position_g"])
        self.daily_trade_limit = int(config["daily_trade_limit"])
        self.max_buys_per_day = max(0, int(config.get("max_buys_per_day", 5)))
        self.max_sells_per_day = max(0, int(config.get("max_sells_per_day", 5)))
        self.entry_cooldown_minutes = max(0, int(config.get("entry_cooldown_minutes", 0)))
        self.initial_cash_g = float(config.get("initial_cash_g", 10.0))
        self.initial_position_g = int(config.get("initial_position_g", 0))
        if self.trade_grams <= 0:
            raise EngineError("单笔克数必须大于0")
        if self.max_position_g <= 0:
            raise EngineError("最大仓位必须大于0")
        if self.daily_trade_limit <= 0:
            raise EngineError("每日次数上限必须大于0")
        if self.fee_rate < 0:
            raise EngineError("手续费率不能为负")
        if self.initial_position_g < 0 or self.initial_position_g > self.max_position_g:
            raise EngineError("初始持仓超出仓位上限")
        if self.initial_cash_g < 0:
            raise EngineError("初始现金不能为负")

        self.now = now or datetime.now()
        self.inception_ts = inception_ts
        self.inception_price = float(inception_price) if inception_price is not None else None
        self.history_days = int(config.get("history_days", 30))
        if inception_ts is not None:
            if self.inception_price is None or self.inception_price <= 0:
                raise EngineError("记忆起点价格无效")
            self.start_ts = inception_ts
            self.start_index = self._find_start_index(strict=True)
            self.start_price = self.inception_price
            self.account_start_ts = inception_ts
        else:
            self.start_ts = self.now - timedelta(days=self.history_days)
            self.start_index = self._find_start_index()
            self.start_price = self.bars[self.start_index].close
            self.account_start_ts = self.bars[self.start_index].ts
        if self.start_price <= 0:
            raise EngineError("起始价格为0")
        self.initial_capital = (self.initial_cash_g + self.initial_position_g) * self.start_price
        self.initial_cash = self.initial_cash_g * self.start_price
        self.last_processed_ts: datetime | None = None
        self.last_processed_index: int | None = None
        self.features = Features.build(self.bars, daily=self.daily)

        self.accounts: dict[str, StrategyState] = {}
        for meta in STRATEGY_METAS:
            self.accounts[meta.key] = StrategyState(
                meta=meta,
                cash=self.initial_cash,
                position=self.initial_position_g,
                avg_cost=self.start_price if self.initial_position_g > 0 else 0.0,
                initial_capital=self.initial_capital,
                position_opened_ts=self.account_start_ts if self.initial_position_g else None,
                position_high=self.start_price if self.initial_position_g else 0.0,
            )
        for index in range(self.start_index, len(self.bars)):
            self._process_bar_index(index)

    def _find_start_index(self, *, strict: bool = False) -> int:
        for index, bar in enumerate(self.bars):
            if strict:
                if bar.ts > self.start_ts:
                    return index
            elif bar.ts >= self.start_ts:
                return index
        if strict:
            return len(self.bars)
        raise EngineError("历史数据没有覆盖所要求的回测区间")

    def _is_tradeable_ts(self, ts: datetime) -> bool:
        if self.inception_ts is not None:
            return ts > self.start_ts
        return ts >= self.start_ts

    def append_bars(self, incoming: list[Bar]) -> BarUpdate:
        """追加新的已完成K线，逐根重放并返回新增成交数。"""
        if not incoming:
            return BarUpdate()
        known = {bar.ts for bar in self.bars}
        fresh = [bar for bar in incoming if bar.ts not in known]
        if not fresh:
            return BarUpdate()
        fresh.sort(key=lambda bar: bar.ts)
        self.bars.extend(fresh)
        self.bars.sort(key=lambda bar: bar.ts)
        self.start_index = self._find_start_index(strict=self.inception_ts is not None)
        self.features = Features.build(self.bars, daily=self.daily)
        update = BarUpdate(new_bars=len(fresh))
        for bar in fresh:
            if not self._is_tradeable_ts(bar.ts):
                continue
            index = self._index_of(bar.ts)
            if index is None or index < self.start_index:
                continue
            if self.last_processed_ts is not None and bar.ts <= self.last_processed_ts:
                continue
            before = sum(len(account.trades) for account in self.accounts.values())
            self._process_bar_index(index)
            after = sum(len(account.trades) for account in self.accounts.values())
            update.new_trades += after - before
        return update

    def update_daily(self, daily: list[DailyBar]) -> None:
        """合并最新日线（只影响之后新K线的网格锚点）。"""
        if not daily:
            return
        merged = {bar.day: bar for bar in self.daily}
        for bar in daily:
            merged[bar.day] = bar
        self.daily = [merged[key] for key in sorted(merged)]
        self.features = Features.build(self.bars, daily=self.daily)

    def _index_of(self, ts: datetime) -> int | None:
        lo, hi = 0, len(self.bars) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            mid_ts = self.bars[mid].ts
            if mid_ts == ts:
                return mid
            if mid_ts < ts:
                lo = mid + 1
            else:
                hi = mid - 1
        return None

    def _process_bar_index(self, index: int) -> None:
        bar = self.bars[index]
        if index < self.start_index or not self._is_tradeable_ts(bar.ts):
            return
        if self.last_processed_ts is not None and bar.ts <= self.last_processed_ts:
            return
        trade_day = trade_day_for(bar.ts)
        price = bar.close
        for key, account in self.accounts.items():
            if account.position > 0:
                if account.position_high <= 0:
                    account.position_high = account.avg_cost or price
                account.position_high = max(account.position_high, price)
            trades_today = [t for t in account.trades if t.trade_day == trade_day]
            ctx = StrategyContext(
                features=self.features,
                index=index,
                daily=self.daily,
                trade_day=trade_day,
                position=account.position,
                avg_cost=account.avg_cost,
                cash=account.cash,
                fee_rate=self.fee_rate,
                trade_grams=self.trade_grams,
                order_grams=self.order_grams,
                max_position_g=self.max_position_g,
                trades_today=trades_today,
                position_opened_ts=account.position_opened_ts,
                position_high=account.position_high,
            )
            decision = evaluate_strategy(key, ctx)
            self._apply_decision(account, bar, trade_day, decision)
            equity = account.mark_equity(price)
            return_pct = account.total_return_pct(price)
            account.equity_curve.append(
                EquityPoint(ts=bar.ts, equity=equity, price=price, return_pct=return_pct)
            )
            account.last_processed_ts = bar.ts
        self.last_processed_ts = bar.ts
        self.last_processed_index = index

    def _apply_decision(
        self,
        account: StrategyState,
        bar: Bar,
        trade_day: date,
        decision: Any,
    ) -> None:
        price = bar.close
        bias = decision.bias if decision.bias in (BUY, SELL, HOLD) else HOLD
        grams = int(decision.grams) if bias in (BUY, SELL) else 0
        action = HOLD
        block_reason: str | None = None
        executed = False
        fee = 0.0
        realized = 0.0

        if bias in (BUY, SELL):
            count = account.daily_counts.get(trade_day, 0)
            if grams not in self.order_grams:
                block_reason = (
                    f"委托克数 {grams}g 不在允许范围 {self.order_grams}"
                )
            elif not in_trading_window(bar.ts):
                block_reason = "非交易时段，仅查看（可交易 08:30–12:00、13:30–17:30）"
            elif bias == BUY:
                buys_today = sum(
                    1 for trade in account.trades
                    if trade.trade_day == trade_day and trade.side == BUY
                )
                last_trade = account.last_trade()
                cooldown = timedelta(minutes=self.entry_cooldown_minutes)
                if account.position + grams > self.max_position_g:
                    block_reason = (
                        f"仓位已满（{account.position}/{self.max_position_g}g），"
                        f"无法买入 {grams}g"
                    )
                elif buys_today >= self.max_buys_per_day:
                    block_reason = f"今日买入已达 {self.max_buys_per_day} 笔"
                elif count >= self.daily_trade_limit:
                    block_reason = f"今日交易已达 {self.daily_trade_limit} 笔上限"
                elif (
                    last_trade is not None
                    and self.entry_cooldown_minutes > 0
                    and bar.ts - last_trade.ts < cooldown
                ):
                    block_reason = (
                        f"冷静期：距上次成交不足 {self.entry_cooldown_minutes} 分钟"
                    )
                elif account.cash + 1e-9 < price * grams:
                    block_reason = (
                        f"现金不足：需要 ¥{price * grams:,.2f}，可用 ¥{account.cash:,.2f}"
                    )
            else:
                sells_today = sum(
                    1 for trade in account.trades
                    if trade.trade_day == trade_day and trade.side == SELL
                )
                if account.position < grams:
                    block_reason = f"持仓不足（{account.position}g），无法卖出 {grams}g"
                elif sells_today >= self.max_sells_per_day:
                    block_reason = f"今日卖出已达 {self.max_sells_per_day} 笔"
                elif count >= self.daily_trade_limit:
                    block_reason = f"今日交易已达 {self.daily_trade_limit} 笔上限"
            if block_reason is None:
                executed = True
                action = bias
                avg_cost_before = account.avg_cost
                if bias == BUY:
                    cost = price * grams
                    old_position = account.position
                    new_position = old_position + grams
                    account.avg_cost = (
                        (account.avg_cost * old_position + cost) / new_position
                        if new_position > 0
                        else price
                    )
                    account.cash -= cost
                    account.position = new_position
                    if old_position == 0:
                        account.position_opened_ts = bar.ts
                        account.position_high = price
                    else:
                        account.position_high = max(account.position_high, price)
                else:
                    notional = price * grams
                    fee = notional * self.fee_rate
                    realized = (price - avg_cost_before) * grams - fee
                    account.cash += notional - fee
                    account.position -= grams
                    account.realized_pnl += realized
                    account.total_fees += fee
                    if account.position == 0:
                        account.avg_cost = 0.0
                        account.position_opened_ts = None
                        account.position_high = 0.0
                account.daily_counts[trade_day] = count + 1
                total_return = account.total_return_pct(price)
                trade = Trade(
                    trade_id=account._next_trade_id,
                    strategy_key=account.meta.key,
                    ts=bar.ts,
                    trade_day=trade_day,
                    side=bias,
                    grams=grams,
                    price=price,
                    fee=fee,
                    cash_after=account.cash,
                    position_after=account.position,
                    avg_cost_before=avg_cost_before,
                    avg_cost_after=account.avg_cost,
                    realized_pnl=realized,
                    total_return_pct=total_return,
                    reason=decision.reason,
                )
                account._next_trade_id += 1
                account.trades.append(trade)

        signal = Signal(
            strategy_key=account.meta.key,
            bar_ts=bar.ts,
            bias=bias,
            action=action,
            grams=grams,
            price=price,
            reason=decision.reason,
            executed=executed,
            block_reason=block_reason if bias in (BUY, SELL) and not executed else None,
            trade_day=trade_day,
        )
        account.signals.append(signal)
        account.last_signal = signal

    # ---------- views ----------
    def account_view(self, price: float | None = None) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        mark = price if price and price > 0 else self.bars[-1].close
        for key, account in self.accounts.items():
            last = account.last_signal
            rows.append(
                {
                    "key": key,
                    "meta": account.meta,
                    "cash": account.cash,
                    "position": account.position,
                    "avg_cost": account.avg_cost,
                    "equity": account.mark_equity(mark),
                    "initial_capital": account.initial_capital,
                    "return_pct": account.total_return_pct(mark),
                    "realized_pnl": account.realized_pnl,
                    "total_fees": account.total_fees,
                    "trades_count": len(account.trades),
                    "last_signal": last,
                    "last_trade": account.last_trade(),
                }
            )
        return rows

    def current_trade_day(self, now: datetime | None = None) -> date:
        return trade_day_for(now or datetime.now())
