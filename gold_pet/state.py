from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Any

from .engine import TradingEngine
from .market import in_trading_window, trading_status
from .models import EquityPoint, IntradayPoint, Quote, Signal, StrategyMeta, Trade


@dataclass(slots=True)
class AccountView:
    meta: StrategyMeta
    cash: float
    position: int
    avg_cost: float
    equity: float
    initial_capital: float
    return_pct: float
    excess_return_pct: float
    return_5d_pct: float
    return_5d_excess_pct: float
    today_return_pct: float
    today_profit_cny: float
    profit_cny: float
    realized_pnl: float
    total_fees: float
    trades_count: int
    today_trades: int
    today_ops: tuple[Trade, ...]
    attitude: str
    attitude_tone: str
    last_signal: Signal | None
    last_action_signal: Signal | None
    last_trade: Trade | None
    last_trade_today: Trade | None
    trades: tuple[Trade, ...]
    equity_curve: tuple[EquityPoint, ...]


@dataclass(slots=True)
class AppSnapshot:
    quote: Quote | None
    accounts: tuple[AccountView, ...]
    current_trade_day: date
    status_text: str
    market_live: bool
    window_open: bool
    can_trade: bool
    now: datetime
    start_price: float
    initial_capital: float
    start_ts: datetime
    end_ts: datetime
    loading: bool
    error: str | None
    data_note: str
    version: int
    quote_seq: int
    benchmark_return_pct: float
    benchmark_5d_return_pct: float
    neural_prediction_pct: float | None
    neural_prediction_day: date | None
    neural_model_train_end: str
    neural_threshold_pct: float
    leader_key: str | None
    leader_return_pct: float | None
    leader_5d_key: str | None
    leader_5d_return_pct: float | None
    latest_trade_today: Trade | None
    latest_trade_today_key: str | None
    latest_trade_any: Trade | None
    latest_trade_any_key: str | None
    recent_trades: tuple[Trade, ...]
    intraday_points: tuple[IntradayPoint, ...]
    price_points_72h: tuple[IntradayPoint, ...]
    price_trading_days: tuple[date, ...]
    intraday_seq: int
    config: dict[str, Any]
    updated_at: datetime

    def account(self, key: str) -> AccountView | None:
        for account in self.accounts:
            if account.meta.key == key:
                return account
        return None


def _account_attitude(signal: Signal | None, position: int) -> tuple[str, str]:
    if signal is None:
        return "观望", "flat"
    blocked_by_time = (signal.block_reason or "").startswith("非交易时段")
    if signal.bias == "BUY":
        if not signal.executed and blocked_by_time:
            return "准备买入", "up"
        return "看多", "up"
    if signal.bias == "SELL":
        if not signal.executed and blocked_by_time:
            return "准备卖出", "down"
        return "看跌", "down"
    if position > 0:
        return "看多", "up"
    return "观望", "flat"


def _price_points_3_trading_days(
    engine: TradingEngine,
    intraday_points: tuple[IntradayPoint, ...],
    now: datetime,
) -> tuple[tuple[date, ...], tuple[IntradayPoint, ...]]:
    """最近 3 个有行情的交易日；周末不进入窗口，前两日用 5 分钟K线补齐。"""
    candidate_dates = {
        bar.ts.date()
        for bar in engine.bars
        if bar.ts.date() <= now.date() and bar.ts.weekday() < 5 and bar.close > 0
    }
    candidate_dates.update(
        point.ts.date()
        for point in intraday_points
        if point.ts.date() <= now.date() and point.ts.weekday() < 5 and point.price > 0
    )
    trading_days = tuple(sorted(candidate_dates)[-3:])
    selected = set(trading_days)
    merged: dict[datetime, IntradayPoint] = {}
    for bar in engine.bars:
        if bar.ts.date() in selected and bar.ts <= now and bar.close > 0:
            merged[bar.ts] = IntradayPoint(ts=bar.ts, price=bar.close, source="5m")
    for point in intraday_points:
        if point.ts.date() in selected and point.ts <= now and point.price > 0:
            merged[point.ts] = point
    return trading_days, tuple(sorted(merged.values(), key=lambda point: point.ts))


def make_snapshot(
    *,
    engine: TradingEngine | None,
    quote: Quote | None,
    config: dict[str, Any],
    now: datetime,
    loading: bool,
    error: str | None,
    data_note: str,
    version: int,
    quote_seq: int,
    intraday_points: tuple[IntradayPoint, ...] = (),
    intraday_seq: int = 0,
) -> AppSnapshot:
    if engine is None:
        return AppSnapshot(
            quote=replace(quote) if quote else None,
            accounts=(),
            current_trade_day=now.date(),
            status_text="加载中" if loading else "离线",
            market_live=False,
            window_open=in_trading_window(now),
            can_trade=False,
            now=now,
            start_price=0.0,
            initial_capital=0.0,
            start_ts=now,
            end_ts=now,
            loading=loading,
            error=error,
            data_note=data_note,
            version=version,
            quote_seq=quote_seq,
            benchmark_return_pct=0.0,
            benchmark_5d_return_pct=0.0,
            neural_prediction_pct=None,
            neural_prediction_day=None,
            neural_model_train_end="",
            neural_threshold_pct=0.0,
            leader_key=None,
            leader_return_pct=None,
            leader_5d_key=None,
            leader_5d_return_pct=None,
            latest_trade_today=None,
            latest_trade_today_key=None,
            latest_trade_any=None,
            latest_trade_any_key=None,
            recent_trades=(),
            intraday_points=tuple(sorted(intraday_points, key=lambda point: point.ts)),
            price_points_72h=(),
            price_trading_days=(),
            intraday_seq=intraday_seq,
            config=config,
            updated_at=now,
        )

    valuation_price = quote.price if quote and quote.price > 0 else engine.bars[-1].close
    current_day = now.date()
    status_text, market_live, window_open, can_trade = trading_status(
        now,
        quote.quote_time if quote else None,
        continuous=bool(quote and quote.source == "jd_zheshang"),
    )
    accounts: list[AccountView] = []
    all_trades: list[Trade] = []
    latest_today: Trade | None = None
    latest_today_key: str | None = None
    latest_any: Trade | None = None
    latest_any_key: str | None = None
    leader_key: str | None = None
    leader_return: float | None = None
    leader_5d_key: str | None = None
    leader_5d_return: float | None = None
    baseline_cutoff = now - timedelta(days=5)
    benchmark = (
        (valuation_price / engine.start_price - 1.0) * 100.0 if engine.start_price > 0 else 0.0
    )
    benchmark_5d_baseline = engine.start_price
    if baseline_cutoff >= engine.account_start_ts:
        for bar in engine.bars:
            if bar.ts <= baseline_cutoff:
                benchmark_5d_baseline = bar.close
            else:
                break
    benchmark_5d = (
        (valuation_price / benchmark_5d_baseline - 1.0) * 100.0
        if benchmark_5d_baseline > 0
        else 0.0
    )
    neural_prediction_pct = engine.features.neural_pred[-1] if engine.features.neural_pred else None
    neural_prediction_day = (
        engine.features.bars[-1].ts.date() if engine.features.bars else None
    )
    for key, state in engine.accounts.items():
        all_trades.extend(state.trades)
        last_today = state.last_trade_today(current_day)
        today_ops = tuple(trade for trade in state.trades if trade.trade_day == current_day)
        today_count = len(today_ops)
        equity = state.mark_equity(valuation_price)
        return_pct = state.total_return_pct(valuation_price)
        baseline_point = None
        for point in state.equity_curve:
            if point.ts <= baseline_cutoff:
                baseline_point = point
            else:
                break
        if baseline_point is None and state.equity_curve:
            baseline_point = state.equity_curve[0]
        baseline_equity = baseline_point.equity if baseline_point else state.initial_capital
        return_5d_pct = (
            (equity / baseline_equity - 1.0) * 100.0 if baseline_equity > 0 else 0.0
        )
        previous_day_equity = state.initial_capital
        for point in state.equity_curve:
            if point.ts.date() < current_day:
                previous_day_equity = point.equity
            else:
                break
        today_return_pct = (
            (equity / previous_day_equity - 1.0) * 100.0
            if previous_day_equity > 0
            else 0.0
        )
        today_profit_cny = equity - previous_day_equity
        profit_cny = equity - state.initial_capital
        last_action_signal = next(
            (signal for signal in reversed(state.signals) if signal.bias != "HOLD"), None
        )
        attitude, attitude_tone = _account_attitude(state.last_signal, state.position)
        accounts.append(
            AccountView(
                meta=state.meta,
                cash=state.cash,
                position=state.position,
                avg_cost=state.avg_cost,
                equity=equity,
                initial_capital=state.initial_capital,
                return_pct=return_pct,
                excess_return_pct=return_pct - benchmark,
                return_5d_pct=return_5d_pct,
                return_5d_excess_pct=return_5d_pct - benchmark_5d,
                today_return_pct=today_return_pct,
                today_profit_cny=today_profit_cny,
                profit_cny=profit_cny,
                realized_pnl=state.realized_pnl,
                total_fees=state.total_fees,
                trades_count=len(state.trades),
                today_trades=today_count,
                today_ops=today_ops,
                attitude=attitude,
                attitude_tone=attitude_tone,
                last_signal=state.last_signal,
                last_action_signal=last_action_signal,
                last_trade=state.last_trade(),
                last_trade_today=last_today,
                trades=tuple(state.trades),
                equity_curve=tuple(state.equity_curve),
            )
        )
        if leader_return is None or return_pct > leader_return:
            leader_return = return_pct
            leader_key = key
        excess_5d_pct = return_5d_pct - benchmark_5d
        if leader_5d_return is None or excess_5d_pct > leader_5d_return:
            leader_5d_return = excess_5d_pct
            leader_5d_key = key
        if last_today is not None and (latest_today is None or last_today.ts >= latest_today.ts):
            latest_today = last_today
            latest_today_key = key
        last_any = state.last_trade()
        if last_any is not None and (latest_any is None or last_any.ts >= latest_any.ts):
            latest_any = last_any
            latest_any_key = key

    status_text_for_snapshot = status_text
    if loading:
        status_text_for_snapshot = "加载中"
        market_live = False
        can_trade = False
    elif data_note.startswith("缓存"):
        status_text_for_snapshot = "缓存数据"
        market_live = False
        can_trade = False
    elif error:
        status_text_for_snapshot = "行情延迟"
        can_trade = False
    recent_trades = tuple(sorted(all_trades, key=lambda trade: trade.ts, reverse=True)[:12])
    price_trading_days, price_points_72h = _price_points_3_trading_days(
        engine, intraday_points, now
    )
    return AppSnapshot(
        quote=replace(quote) if quote else None,
        accounts=tuple(accounts),
        current_trade_day=current_day,
        status_text=status_text_for_snapshot,
        market_live=market_live,
        window_open=window_open,
        can_trade=can_trade and not loading and not error and not data_note.startswith("缓存"),
        now=now,
        start_price=engine.start_price,
        initial_capital=engine.initial_capital,
        start_ts=engine.account_start_ts,
        end_ts=engine.last_processed_ts or engine.account_start_ts,
        loading=loading,
        error=error,
        data_note=data_note,
        version=version,
        quote_seq=quote_seq,
        benchmark_return_pct=benchmark,
        benchmark_5d_return_pct=benchmark_5d,
        neural_prediction_pct=neural_prediction_pct,
        neural_prediction_day=neural_prediction_day,
        neural_model_train_end=engine.features.neural_train_end,
        neural_threshold_pct=engine.features.neural_threshold_pct,
        leader_key=leader_key,
        leader_return_pct=leader_return,
        leader_5d_key=leader_5d_key,
        leader_5d_return_pct=leader_5d_return,
        latest_trade_today=latest_today,
        latest_trade_today_key=latest_today_key,
        latest_trade_any=latest_any,
        latest_trade_any_key=latest_any_key,
        recent_trades=recent_trades,
        intraday_points=tuple(sorted(intraday_points, key=lambda point: point.ts)),
        price_points_72h=price_points_72h,
        price_trading_days=price_trading_days,
        intraday_seq=intraday_seq,
        config=config,
        updated_at=now,
    )
