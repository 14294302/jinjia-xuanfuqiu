from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import sqrt
from typing import Any

from .models import Bar, DailyBar, StrategyMeta, Trade

# 五个流派，各自独立模拟账户、独立统计人民币盈亏。
STRATEGY_METAS: list[StrategyMeta] = [
    StrategyMeta(
        key="grid",
        name="网格波段派",
        school="网格波段",
        description="昨结算价为轴，跌 0.80% 按 1/2/3/2/2g 买一格，成本反弹 1.00% 止盈",
        rule=(
            "以昨结算价为轴，价格每下移 0.80% 按 1/2/3/2/2g 买入（每日最多 5 笔，持仓不超过 10g）；"
            "持仓均价反弹 1.00%（覆盖 0.40% 卖出费后净约 +0.60%）按 1–3g 分批卖出止盈。"
        ),
        color="#A38CB5",
    ),
    StrategyMeta(
        key="oversold",
        name="极端超跌派",
        school="均值回归",
        description="布林下轨 + RSI 超卖 + 24 小时均价偏离，专抓急跌错杀",
        rule=(
            "5分钟均值回归：收盘跌破布林下轨(20,2.0)、RSI14<30、价格较近24小时均价低 0.80% 以上时"
            "买入 2–3g（RSI14<25或偏离≤-1.00%时买 3g）；持仓时价格再低于持仓均价 0.40% 且仍超卖，"
            "可加仓 2–3g；收盘站上布林中轨且浮盈≥0.80% 时卖出 1–3g；"
            "持仓满 3 个交易日仍未盈利且跌破 48 根前低时止损 1–3g。"
        ),
        color="#C47D7D",
    ),
    StrategyMeta(
        key="resonance",
        name="趋势共振派",
        school="多周期共振",
        description="日线定方向，5分钟回踩 EMA72 低吸，1.2% 后启动移动止盈",
        rule=(
            "日线趋势向上（当前价在20日均线上方、日线MACD柱不为负）时，"
            "5分钟回踩 EMA72 附近企稳，或 RSI14 回到 40–50 后拐头向上，买入 2–3g；"
            "浮盈达到 1.20% 后启动 0.40% 移动止盈，从持仓最高收盘价回撤 0.40% 时卖出 1–3g；"
            "日线趋势不成立时不开新仓。"
        ),
        color="#6F9BA6",
    ),
    StrategyMeta(
        key="breakout",
        name="趋势突破派",
        school="通道突破",
        description="唐奇安 48 根 5 分钟通道，首次突破才动手，默认 2–3g",
        rule=(
            "唐奇安 48 根 5 分钟通道：收盘首次突破前高 0.06% 且 ATR14≥0.15%、RSI14<72 时"
            "买入 2–3g（ATR≥0.18% 时 3g）；收盘首次跌破前低 0.06% 时卖出，单次最多 3g。"
        ),
        color="#8CA995",
    ),
    StrategyMeta(
        key="hft",
        name="高频短线派",
        school="高频交易",
        description="EMA4/12 日内快进快出，3g 强信号 + 1g 弱信号试探",
        rule=(
            "5分钟日内短线：EMA4 上穿 EMA12、EMA12>EMA24>EMA72、RSI7<68 且 ATR14≥0.10% 时"
            "买入 1–3g（ATR≥0.14% 且 EMA72 抬升时 3g，否则 1g）；"
            "浮盈达到 0.80% 或 EMA4 下穿 EMA12 时卖出，单次最多 3g；17:20 前清仓不留隔夜。"
        ),
        color="#C09378",
    ),
]
STRATEGY_BY_KEY: dict[str, StrategyMeta] = {meta.key: meta for meta in STRATEGY_METAS}

BUY = "BUY"
SELL = "SELL"
HOLD = "HOLD"


@dataclass(slots=True)
class StrategyDecision:
    bias: str
    grams: int
    reason: str


@dataclass(slots=True)
class Features:
    """所有指标都只使用当前及之前的K线，禁止未来函数。"""

    bars: list[Bar]
    ema4: list[float]
    ema12: list[float]
    ema24: list[float]
    ema48: list[float]
    ema72: list[float]
    ema200: list[float]
    rsi7: list[float | None]
    rsi14: list[float | None]
    macd_dif: list[float]
    macd_dea: list[float]
    macd_hist: list[float]
    atr14: list[float | None]
    atr14_pct: list[float]
    donchian_high: list[float | None]
    donchian_low: list[float | None]
    prev_donchian_high: list[float | None]
    prev_donchian_low: list[float | None]
    bb_upper: list[float | None]
    bb_mid: list[float | None]
    bb_lower: list[float | None]
    mean24: list[float | None]
    daily_ma20: list[float | None]
    daily_macd_hist: list[float | None]
    daily_ma20_up: list[bool]
    daily_macd_up: list[bool]

    @classmethod
    def build(cls, bars: list[Bar], daily: list[DailyBar] | None = None) -> "Features":
        highs = [bar.high for bar in bars]
        lows = [bar.low for bar in bars]
        closes = [bar.close for bar in bars]
        n = len(bars)

        ema4 = _ema(closes, 4)
        ema12 = _ema(closes, 12)
        ema24 = _ema(closes, 24)
        ema48 = _ema(closes, 48)
        ema72 = _ema(closes, 72)
        ema200 = _ema(closes, 200)
        rsi7 = _rsi(closes, 7)
        rsi14 = _rsi(closes, 14)
        dif, dea, hist = _macd(closes)
        atr14 = _atr(highs, lows, closes, 14)
        atr14_pct = [
            (atr / closes[i] * 100.0) if atr is not None and closes[i] > 0 else 0.0
            for i, atr in enumerate(atr14)
        ]
        bb_upper, bb_mid, bb_lower = _bollinger(closes, 20, 2.0)
        mean24 = _rolling_mean(closes, 288)
        daily_ma20, daily_macd_hist, daily_ma20_up, daily_macd_up = _daily_bias(
            bars, daily or []
        )

        window = 48
        donchian_high: list[float | None] = [None] * n
        donchian_low: list[float | None] = [None] * n
        prev_high: list[float | None] = [None] * n
        prev_low: list[float | None] = [None] * n
        for i in range(window, n):
            donchian_high[i] = max(highs[i - window : i])
            donchian_low[i] = min(lows[i - window : i])
        for i in range(window + 1, n):
            prev_high[i] = max(highs[i - window - 1 : i - 1])
            prev_low[i] = min(lows[i - window - 1 : i - 1])
        return cls(
            bars=bars,
            ema4=ema4,
            ema12=ema12,
            ema24=ema24,
            ema48=ema48,
            ema72=ema72,
            ema200=ema200,
            rsi7=rsi7,
            rsi14=rsi14,
            macd_dif=dif,
            macd_dea=dea,
            macd_hist=hist,
            atr14=atr14,
            atr14_pct=atr14_pct,
            donchian_high=donchian_high,
            donchian_low=donchian_low,
            prev_donchian_high=prev_high,
            prev_donchian_low=prev_low,
            bb_upper=bb_upper,
            bb_mid=bb_mid,
            bb_lower=bb_lower,
            mean24=mean24,
            daily_ma20=daily_ma20,
            daily_macd_hist=daily_macd_hist,
            daily_ma20_up=daily_ma20_up,
            daily_macd_up=daily_macd_up,
        )


@dataclass(slots=True)
class StrategyContext:
    features: Features
    index: int
    daily: list[DailyBar]
    trade_day: date
    position: int
    avg_cost: float
    cash: float
    fee_rate: float
    trade_grams: int
    order_grams: tuple[int, ...]
    max_position_g: int
    trades_today: list[Trade]
    position_opened_ts: datetime | None
    position_high: float


def evaluate_strategy(key: str, ctx: StrategyContext) -> StrategyDecision:
    if key == "grid":
        return _grid(ctx)
    if key == "oversold":
        return _oversold(ctx)
    if key == "resonance":
        return _resonance(ctx)
    if key == "breakout":
        return _breakout(ctx)
    if key == "hft":
        return _hft(ctx)
    raise KeyError(f"未知流派: {key}")


def _hold(reason: str, grams: int = 0) -> StrategyDecision:
    return StrategyDecision(HOLD, grams, reason)


def _buy(reason: str, grams: int) -> StrategyDecision:
    return StrategyDecision(BUY, grams, reason)


def _sell(reason: str, grams: int) -> StrategyDecision:
    return StrategyDecision(SELL, grams, reason)


def _buy_size(ctx: StrategyContext, wanted: int) -> int:
    """按现金和剩余仓位，从允许的 1/2/3g 中取不超过 wanted 的最大一档。"""
    price = ctx.features.bars[ctx.index].close
    if price <= 0:
        return 0
    remaining = max(0, ctx.max_position_g - ctx.position)
    affordable = int(ctx.cash // price)
    cap = min(int(wanted), remaining, affordable)
    choices = [grams for grams in ctx.order_grams if grams <= cap]
    return max(choices, default=0)


def _sell_size(ctx: StrategyContext, wanted: int = 3) -> int:
    """卖出时也从 1/2/3g 中取一档，绝不超出当前持仓。"""
    cap = min(int(wanted), ctx.position)
    choices = [grams for grams in ctx.order_grams if grams <= cap]
    return max(choices, default=0)


def _holding_trade_days(ctx: StrategyContext) -> int:
    """按工作日计算持仓经过的交易日数；周末不计入。"""
    if ctx.position_opened_ts is None:
        return 0
    current = ctx.position_opened_ts.date()
    if ctx.trade_day <= current:
        return 0
    days = 0
    while current < ctx.trade_day:
        current += timedelta(days=1)
        if current.weekday() < 5:
            days += 1
    return days


def _oversold(ctx: StrategyContext) -> StrategyDecision:
    f = ctx.features
    i = ctx.index
    if i < 20:
        return _hold("等待布林带和24小时均价")
    bar = f.bars[i]
    close = bar.close
    bb_lower = f.bb_lower[i]
    bb_mid = f.bb_mid[i]
    rsi = f.rsi14[i]
    mean24 = f.mean24[i]

    if ctx.position > 0 and ctx.avg_cost > 0:
        if (
            bb_mid is not None
            and close > bb_mid
            and close >= ctx.avg_cost * 1.008
        ):
            grams = _sell_size(ctx)
            return _sell(
                f"站上布林中轨 {bb_mid:.2f}，浮盈≥0.80%，均值回归止盈 {grams}g",
                grams,
            )
        hold_days = _holding_trade_days(ctx)
        low48 = f.donchian_low[i]
        if (
            hold_days >= 3
            and close < ctx.avg_cost * 1.004
            and low48 is not None
            and close < low48
        ):
            grams = _sell_size(ctx)
            return _sell(
                f"持仓 {hold_days} 个交易日仍未盈利且跌破48根前低 {low48:.2f}，"
                f"时间止损 {grams}g",
                grams,
            )

    if bb_lower is None or rsi is None or mean24 is None or mean24 <= 0:
        return _hold("等待布林下轨、RSI14 和24小时均价")
    deviation = (close / mean24 - 1.0) * 100.0
    if not (close < bb_lower and rsi < 30 and deviation <= -0.8):
        return _hold(
            f"未达超跌：现价 {close:.2f}，布林下轨 {bb_lower:.2f}，"
            f"RSI14={rsi:.1f}，较24h均价 {deviation:+.2f}%"
        )
    if ctx.position > 0 and close > ctx.avg_cost * 0.996:
        return _hold(
            f"超跌条件仍在，但现价未比持仓均价低 0.40%"
            f"（均价 {ctx.avg_cost:.2f}），不追加"
        )
    wanted = 3 if (rsi < 25 or deviation <= -1.0) else 2
    grams = _buy_size(ctx, wanted)
    if grams <= 0:
        return _hold("出现超跌，但仓位已满或现金不足")
    return _buy(
        f"跌破布林下轨 {bb_lower:.2f}，RSI14={rsi:.1f}，较24h均价 {deviation:+.2f}%，"
        f"极端超跌买入 {grams}g",
        grams,
    )


def _resonance(ctx: StrategyContext) -> StrategyDecision:
    f = ctx.features
    i = ctx.index
    if i < 200:
        return _hold("等待200根5分钟K线和日线趋势")
    bar = f.bars[i]
    close = bar.close
    high_since_entry = max(ctx.position_high, ctx.avg_cost)

    if ctx.position > 0 and ctx.avg_cost > 0:
        trailing_active = high_since_entry >= ctx.avg_cost * 1.012
        if trailing_active and close <= high_since_entry * (1.0 - 0.004):
            grams = _sell_size(ctx)
            return _sell(
                f"浮盈曾达1.20%后回撤0.40%（最高 {high_since_entry:.2f}，"
                f"现价 {close:.2f}），移动止盈 {grams}g",
                grams,
            )
        return _hold(
            f"持有中；最高 {high_since_entry:.2f}，"
            f"{'已启动' if trailing_active else '未启动'} 0.40% 移动止盈"
        )

    if not f.daily_ma20_up[i] or not f.daily_macd_up[i]:
        return _hold("日线趋势不成立：价格未站上20日均线或日线MACD柱为负，空仓等待")
    ema72 = f.ema72[i]
    prev_close = f.bars[i - 1].close
    low = bar.low
    rsi = f.rsi14[i]
    prev_rsi = f.rsi14[i - 1]
    near_ema72 = low <= ema72 * 1.004 and close > ema72
    stabilized = close > bar.open and close > prev_close
    rsi_turn = (
        rsi is not None
        and prev_rsi is not None
        and 40.0 <= rsi <= 50.0
        and rsi > prev_rsi
        and close > ema72
    )
    if not ((near_ema72 and stabilized) or rsi_turn):
        return _hold(
            f"日线向上，等待回踩EMA72企稳或RSI14拐头；"
            f"现价 {close:.2f}，EMA72 {ema72:.2f}"
        )
    wanted = 3 if rsi_turn and f.daily_macd_hist[i] is not None and f.daily_macd_hist[i] > 0 else 2
    grams = _buy_size(ctx, wanted)
    if grams <= 0:
        return _hold("共振买点出现，但仓位已满或现金不足")
    return _buy(
        f"日线趋势向上（MA20上方、MACD柱非负），5分钟回踩EMA72企稳/RSI拐头，"
        f"买入 {grams}g",
        grams,
    )


def _hft(ctx: StrategyContext) -> StrategyDecision:
    f = ctx.features
    i = ctx.index
    if i < 1:
        return _hold("等待足够K线")
    fee = max(0.0, ctx.fee_rate)
    target_pct = 0.008  # 0.8%，覆盖 0.4% 费后约 +0.4%
    min_atr = 0.10  # ATR14 百分比阈值，单位是百分数
    bar = f.bars[i]
    if ctx.position > 0 and bar.ts.hour * 60 + bar.ts.minute >= 17 * 60 + 20:
        grams = _sell_size(ctx)
        return _sell(f"17:20 尾盘清仓，不留隔夜，卖出 {grams}g", grams)
    if (
        ctx.position > 0
        and ctx.avg_cost > 0
        and bar.close >= ctx.avg_cost * (1.0 + target_pct)
    ):
        grams = _sell_size(ctx)
        return _sell(
            f"浮盈达到 {target_pct * 100:.2f}%（已覆盖 {fee * 100:.2f}% 卖出费），"
            f"短线止盈 {grams}g",
            grams,
        )

    crossed_up = f.ema4[i - 1] <= f.ema12[i - 1] and f.ema4[i] > f.ema12[i]
    crossed_down = f.ema4[i - 1] >= f.ema12[i - 1] and f.ema4[i] < f.ema12[i]
    if crossed_down and ctx.position > 0:
        return _sell(f"EMA4 下穿 EMA12，短线离场 {_sell_size(ctx)}g", _sell_size(ctx))
    if ctx.position > 0:
        return _hold("持仓中，等待止盈、死叉或17:20清仓，不叠加仓位")

    atr_pct = f.atr14_pct[i]
    if atr_pct < min_atr:
        return _hold(
            f"ATR14={atr_pct:.2f}% 低于 {min_atr:.2f}%，波动不够，暂不交易",
        )
    rsi7 = f.rsi7[i]
    if crossed_up:
        if f.ema12[i] <= f.ema24[i]:
            return _hold("EMA4 金叉，但 EMA12 尚未站上 EMA24，趋势不明，不追")
        if f.ema24[i] <= f.ema72[i]:
            return _hold("EMA4 金叉，但 EMA24 仍在 EMA72 下方，逆势不做多")
        if rsi7 is not None and rsi7 >= 68:
            return _hold(f"EMA4 金叉，但 RSI7={rsi7:.1f} 偏高，不追")
        wanted = 3 if atr_pct >= 0.14 and f.ema72[i] > f.ema72[i - 6] else 1
        grams = _buy_size(ctx, wanted)
        if grams <= 0:
            return _hold("出现金叉，但仓位已满或现金不足")
        rsi_text = f"{rsi7:.1f}" if rsi7 is not None else "—"
        return _buy(
            f"EMA4 上穿 EMA12，EMA12>EMA24>EMA72，RSI7={rsi_text}，"
            f"ATR14={atr_pct:.2f}%，短线买入 {grams}g",
            grams,
        )
    return _hold("等待 EMA4/EMA12 金叉")


def _tech(ctx: StrategyContext) -> StrategyDecision:
    f = ctx.features
    i = ctx.index
    if i < 2:
        return _hold("等待足够K线")
    fee = max(0.0, ctx.fee_rate)
    min_atr = 0.12  # 百分数口径
    hist_now = f.macd_hist[i]
    hist_prev = f.macd_hist[i - 1]
    rsi = f.rsi14[i]
    crossed_up = hist_prev <= 0 < hist_now
    crossed_down = hist_prev >= 0 > hist_now

    if crossed_down and ctx.position > 0:
        grams = _sell_size(ctx)
        return _sell(f"MACD 柱由正转负（死叉），卖出 {grams}g", grams)
    if rsi is not None and rsi >= 78 and ctx.position > 0:
        grams = _sell_size(ctx)
        return _sell(f"RSI14={rsi:.1f} 进入超买区，止盈卖出 {grams}g", grams)

    atr_pct = f.atr14_pct[i]
    if atr_pct < min_atr:
        return _hold(
            f"ATR14={atr_pct:.2f}% 低于 {min_atr:.2f}%，暂不交易",
        )
    if crossed_up:
        if f.ema24[i] <= f.ema72[i]:
            return _hold("MACD 金叉，但 EMA24 仍在 EMA72 下方，逆势不做多")
        if f.macd_dif[i] <= 0:
            return _hold("MACD 金叉，但 DIF 仍在零轴下方，趋势不够强")
        if rsi is not None and rsi >= 60:
            return _hold(f"MACD 金叉，但 RSI14={rsi:.1f} 偏高，不追")
        wanted = 2
        if atr_pct >= 0.15:
            wanted = 3
        grams = _buy_size(ctx, wanted)
        if grams <= 0:
            return _hold("出现金叉，但仓位已满或现金不足")
        rsi_text = f"{rsi:.1f}" if rsi is not None else "—"
        return _buy(
            f"MACD 柱由负转正，DIF>0，EMA24>EMA72，RSI14={rsi_text}，"
            f"ATR14={atr_pct:.2f}%，买入 {grams}g",
            grams,
        )
    return _hold("等待 MACD 金叉或超买止盈条件")


def _candle(ctx: StrategyContext) -> StrategyDecision:
    f = ctx.features
    i = ctx.index
    if i < 2:
        return _hold("等待足够K线")
    fee = max(0.0, ctx.fee_rate)
    min_atr = 0.14  # 百分数口径
    atr_pct = f.atr14_pct[i]
    if atr_pct < min_atr:
        return _hold(
            f"ATR14={atr_pct:.2f}% 低于 {min_atr:.2f}%，形态胜率不足以覆盖费用",
        )
    names = _candle_patterns(f.bars, i)
    rsi = f.rsi14[i]
    close = f.bars[i].close
    ema24 = f.ema24[i]
    ema72 = f.ema72[i]
    dif = f.macd_dif[i]
    bullish_reversal = {"看涨吞没", "锤子线"}
    bullish_continuation = {"阳线实体", "三连阳"}
    bearish_reversal = {"看跌吞没", "射击之星"}
    bearish_continuation = {"阴线实体", "三连阴"}
    bull_rev = [name for name in names if name in bullish_reversal]
    bull_cont = [name for name in names if name in bullish_continuation]
    bear_rev = [name for name in names if name in bearish_reversal]
    bear_cont = [name for name in names if name in bearish_continuation]

    buy_reasons: list[str] = []
    sell_reasons: list[str] = []
    rsi_text = f"{rsi:.1f}" if rsi is not None else "—"
    rsi_buy_ok = rsi is not None and 40 <= rsi <= 53
    rsi_sell_ok = rsi is not None and 34 <= rsi <= 60
    trend_up = close > ema24 and close > ema72 and dif > 0
    if bull_rev and trend_up and rsi is not None and 40 <= rsi < 50:
        buy_reasons.append(f"{'/'.join(bull_rev)}，RSI14={rsi_text}<50，趋势向上")
    if bull_cont and trend_up and rsi_buy_ok:
        buy_reasons.append(f"{'/'.join(bull_cont)}，站上 EMA24/72，RSI14={rsi_text}")
    if bear_rev and close < ema24 and rsi_sell_ok and rsi > 50:
        sell_reasons.append(f"{'/'.join(bear_rev)}，RSI14={rsi_text}>50，跌破 EMA24")
    if bear_cont and close < ema24 and rsi_sell_ok:
        sell_reasons.append(f"{'/'.join(bear_cont)}且跌破 EMA24，RSI14={rsi_text}")

    if buy_reasons and sell_reasons:
        return _hold("同时出现多空K线形态，信号冲突，观望")
    if buy_reasons:
        wanted = 3 if bull_rev else 2
        grams = _buy_size(ctx, wanted)
        if grams <= 0:
            return _hold("出现看涨形态，但仓位已满或现金不足")
        return _buy("；".join(buy_reasons) + f"，买入 {grams}g", grams)
    if sell_reasons:
        wanted = 3 if bear_rev else 2
        grams = _sell_size(ctx, wanted)
        if grams <= 0:
            return _hold("出现看跌形态，但当前无持仓")
        return _sell("；".join(sell_reasons) + f"，卖出 {grams}g", grams)
    return _hold("未出现有效K线形态")


def _candle_patterns(bars: list[Bar], i: int) -> list[str]:
    names: list[str] = []
    if i < 0:
        return names
    cur = bars[i]
    cur_open, cur_close, cur_high, cur_low = cur.open, cur.close, cur.high, cur.low
    cur_range = cur_high - cur_low
    cur_body = abs(cur_close - cur_open)
    cur_bull = cur_close > cur_open
    cur_bear = cur_close < cur_open
    if cur_range > 0:
        upper = cur_high - max(cur_open, cur_close)
        lower = min(cur_open, cur_close) - cur_low
        if i >= 1:
            prev = bars[i - 1]
            prev_body = abs(prev.close - prev.open)
            prev_bear = prev.close < prev.open
            prev_bull = prev.close > prev.open
            if (
                cur_bull
                and prev_bear
                and cur_open <= prev.close
                and cur_close >= prev.open
                and cur_body > prev_body
            ):
                names.append("看涨吞没")
            if (
                cur_bear
                and prev_bull
                and cur_open >= prev.close
                and cur_close <= prev.open
                and cur_body > prev_body
            ):
                names.append("看跌吞没")
        if (
            cur_body <= cur_range * 0.45
            and lower >= cur_body * 2.0
            and upper <= cur_range * 0.35
        ):
            names.append("锤子线")
        if (
            cur_body <= cur_range * 0.45
            and upper >= cur_body * 2.0
            and lower <= cur_range * 0.35
        ):
            names.append("射击之星")
        if cur_bull and cur_body >= cur_range * 0.75:
            names.append("阳线实体")
        if cur_bear and cur_body >= cur_range * 0.75:
            names.append("阴线实体")
    if i >= 2:
        last3 = bars[i - 2 : i + 1]
        if all(bar.close > bar.open for bar in last3):
            bodies_ok = all(
                (bar.close - bar.open) >= max(bar.high - bar.low, 1e-9) * 0.45
                for bar in last3
            )
            closes_up = last3[0].close < last3[1].close < last3[2].close
            if bodies_ok and closes_up:
                names.append("三连阳")
        if all(bar.close < bar.open for bar in last3):
            bodies_ok = all(
                (bar.open - bar.close) >= max(bar.high - bar.low, 1e-9) * 0.45
                for bar in last3
            )
            closes_down = last3[0].close > last3[1].close > last3[2].close
            if bodies_ok and closes_down:
                names.append("三连阴")
    return names


def _breakout(ctx: StrategyContext) -> StrategyDecision:
    f = ctx.features
    i = ctx.index
    if i < 49:
        return _hold("等待足够K线")
    fee = max(0.0, ctx.fee_rate)
    min_atr = 0.15  # 百分数口径
    atr_pct = f.atr14_pct[i]
    if atr_pct < min_atr:
        return _hold(
            f"ATR14={atr_pct:.2f}% 低于 {min_atr:.2f}%，突破幅度不足以覆盖费用",
        )
    high = f.donchian_high[i]
    low = f.donchian_low[i]
    prev_high = f.prev_donchian_high[i]
    prev_low = f.prev_donchian_low[i]
    if high is None or low is None or prev_high is None or prev_low is None:
        return _hold("等待足够K线")
    buffer = max(0.0005, fee * 0.15)
    close = f.bars[i].close
    prev_close = f.bars[i - 1].close
    if close > high * (1.0 + buffer) and prev_close <= prev_high * (1.0 + buffer):
        if f.rsi14[i] is not None and f.rsi14[i] >= 72:
            return _hold("突破成立，但 RSI14 已偏高，不追")
        wanted = 3 if atr_pct >= 0.18 else 2
        grams = _buy_size(ctx, wanted)
        if grams <= 0:
            return _hold("突破成立，但仓位已满或现金不足")
        return _buy(
            f"首次突破48根高点 {high:.2f}（+{buffer * 100:.2f}%），"
            f"ATR14={atr_pct:.2f}%，买入 {grams}g",
            grams,
        )
    if (
        close < low * (1.0 - buffer)
        and prev_close >= prev_low * (1.0 - buffer)
        and ctx.position > 0
    ):
        grams = _sell_size(ctx)
        return _sell(
            f"首次跌破48根低点 {low:.2f}（-{buffer * 100:.2f}%），卖出 {grams}g",
            grams,
        )
    return _hold(f"价格位于48根通道 {low:.2f} ~ {high:.2f} 内")


def _grid(ctx: StrategyContext) -> StrategyDecision:
    anchor = _previous_settlement(ctx.daily, ctx.trade_day)
    if anchor is None or anchor <= 0:
        return _hold("缺少昨结算价，等待日线数据")
    f = ctx.features
    i = ctx.index
    bar = f.bars[i]
    fee = max(0.0, ctx.fee_rate)
    step = 0.008
    take_profit = 0.010  # 1.0%，覆盖 0.4% 卖出费后净约 0.6%
    if ctx.position > 0 and ctx.avg_cost > 0:
        target = ctx.avg_cost * (1.0 + take_profit)
        if bar.close >= target:
            grams = _sell_size(ctx)
            return _sell(
                f"持仓均价 {ctx.avg_cost:.2f}，现价达到成本上浮 {take_profit * 100:.2f}%"
                f"（含 {fee * 100:.2f}% 卖出费），网格止盈 {grams}g",
                grams,
            )
    buys_today = sum(1 for trade in ctx.trades_today if trade.side == BUY)
    level = buys_today + 1
    trigger = anchor * (1.0 - step * level)
    if bar.close <= trigger:
        discount = (bar.close / anchor - 1.0) * 100.0
        level_sizes = (1, 2, 3, 2, 2)
        wanted = level_sizes[min(level - 1, len(level_sizes) - 1)]
        grams = _buy_size(ctx, wanted)
        if grams <= 0:
            return _hold(
                f"昨结算 {anchor:.2f}，触发第 {level} 格，但仓位已满或现金不足"
            )
        return _buy(
            f"昨结算 {anchor:.2f}，现价较轴 {discount:.2f}%，"
            f"触发第 {level} 格买入 {grams}g（每格 {step * 100:.2f}%）",
            grams,
        )
    dist = (bar.close / anchor - 1.0) * 100.0
    return _hold(
        f"昨结算 {anchor:.2f}，现价偏离 {dist:+.2f}%，未触达第 {level} 格（-{step * level * 100:.2f}%）"
    )


def _previous_settlement(daily: list[DailyBar], trade_day: date) -> float | None:
    for bar in reversed(daily):
        if bar.day < trade_day:
            value = bar.settlement if bar.settlement > 0 else bar.close
            if value > 0:
                return value
    return None


# ---------------- indicators ----------------
def _ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [values[0]]
    for value in values[1:]:
        out.append(out[-1] + alpha * (value - out[-1]))
    return out


def _rsi(values: list[float], period: int) -> list[float | None]:
    n = len(values)
    out: list[float | None] = [None] * n
    if n <= period:
        return out
    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        diff = values[i] - values[i - 1]
        if diff > 0:
            gains[i] = diff
        elif diff < 0:
            losses[i] = -diff
    avg_gain = sum(gains[1 : period + 1]) / period
    avg_loss = sum(losses[1 : period + 1]) / period
    out[period] = _rsi_value(avg_gain, avg_loss)
    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i] = _rsi_value(avg_gain, avg_loss)
    return out


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        return 50.0 if avg_gain == 0 else 100.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def _macd(values: list[float]) -> tuple[list[float], list[float], list[float]]:
    ema12 = _ema(values, 12)
    ema26 = _ema(values, 26)
    dif = [a - b for a, b in zip(ema12, ema26)]
    dea = _ema(dif, 9) if dif else []
    hist = [(a - b) * 2.0 for a, b in zip(dif, dea)]
    return dif, dea, hist


def _atr(
    highs: list[float], lows: list[float], closes: list[float], period: int
) -> list[float | None]:
    n = len(highs)
    out: list[float | None] = [None] * n
    if n == 0:
        return out
    tr = [0.0] * n
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
    if n < period:
        return out
    running = sum(tr[:period])
    out[period - 1] = running / period
    for i in range(period, n):
        running += tr[i] - tr[i - period]
        out[i] = running / period
    return out


def _bollinger(
    values: list[float], period: int = 20, mult: float = 2.0
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    n = len(values)
    upper: list[float | None] = [None] * n
    mid: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n
    if n < period:
        return upper, mid, lower
    for i in range(period - 1, n):
        window = values[i - period + 1 : i + 1]
        mean = sum(window) / period
        variance = sum((value - mean) ** 2 for value in window) / period
        deviation = sqrt(variance)
        upper[i] = mean + mult * deviation
        mid[i] = mean
        lower[i] = mean - mult * deviation
    return upper, mid, lower


def _rolling_mean(values: list[float], window: int) -> list[float | None]:
    n = len(values)
    out: list[float | None] = [None] * n
    if n < window:
        return out
    running = sum(values[:window])
    out[window - 1] = running / window
    for i in range(window, n):
        running += values[i] - values[i - window]
        out[i] = running / window
    return out


def _daily_bias(
    bars: list[Bar], daily: list[DailyBar]
) -> tuple[
    list[float | None],
    list[float | None],
    list[bool],
    list[bool],
]:
    """把每个5分钟bar映射到“之前已收盘日线”的MA20和MACD柱，避免未来函数。"""
    n = len(bars)
    ma20_values: list[float | None] = [None] * n
    macd_values: list[float | None] = [None] * n
    ma20_up: list[bool] = [False] * n
    macd_up: list[bool] = [False] * n
    if not daily:
        return ma20_values, macd_values, ma20_up, macd_up

    ordered = sorted(daily, key=lambda item: item.day)
    days = [item.day for item in ordered]
    closes = [item.close for item in ordered]
    ma20_series = _ema(closes, 20)
    dif, _dea, hist = _macd(closes)
    for i, bar in enumerate(bars):
        daily_index = bisect_left(days, bar.ts.date()) - 1
        if daily_index < 0:
            continue
        ma20 = ma20_series[daily_index]
        macd_hist = hist[daily_index]
        ma20_values[i] = ma20
        macd_values[i] = macd_hist
        # 日线收盘和当前价都站上20日均线，避免开盘瞬间冲上均线就追入。
        ma20_up[i] = ma20 > 0 and closes[daily_index] > ma20 and bar.close > ma20
        macd_up[i] = macd_hist >= 0
    return ma20_values, macd_values, ma20_up, macd_up
