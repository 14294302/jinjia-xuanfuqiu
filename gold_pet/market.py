from __future__ import annotations

from datetime import date, datetime, time, timedelta

# 上期所黄金期货行情时段（北京时间）
DAY_SESSIONS = ((time(9, 0), time(10, 15)), (time(10, 30), time(11, 30)), (time(13, 30), time(15, 0)))
NIGHT_START = time(21, 0)
NIGHT_END = time(2, 30)

# 用户限定的交易时段：只有这两个时段允许模拟成交。
TRADING_WINDOWS = ((time(8, 30), time(12, 0)), (time(13, 30), time(17, 30)))


def next_weekday(day: date) -> date:
    candidate = day + timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def trade_day_for(ts: datetime) -> date:
    """上期所交易日归属：夜盘归下一交易日；周五夜盘归下周一。"""
    day = ts.date()
    if day.weekday() >= 5:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        return day
    if ts.time() >= time(20, 30):
        return next_weekday(day)
    return day


def session_name(now: datetime) -> str | None:
    """返回当前所属行情时段名称；不在时段内返回 None。"""
    clock = now.time()
    weekday = now.weekday()  # 周一=0
    if weekday < 5:
        for start, end in DAY_SESSIONS:
            if start <= clock <= end:
                return "日盘"
        if clock >= NIGHT_START:
            return "夜盘"
    # 夜盘跨零点：周二至周六凌晨 00:00-02:30
    if weekday in (1, 2, 3, 4, 5) and clock <= NIGHT_END:
        return "夜盘"
    return None


def in_trading_window(ts: datetime) -> bool:
    """用户限定的可成交时段（仅周一至周五，按自然日）。"""
    if ts.weekday() >= 5:
        return False
    clock = ts.time()
    return any(start <= clock <= end for start, end in TRADING_WINDOWS)


def quote_is_fresh(now: datetime, quote_time: datetime | None, max_age: int = 180) -> bool:
    if quote_time is None:
        return False
    age = (now - quote_time).total_seconds()
    if age < -120:
        age = abs(age)
    return age <= max_age


def trading_status(
    now: datetime, quote_time: datetime | None, *, continuous: bool = False
) -> tuple[str, bool, bool, bool]:
    """返回 (状态文字, 行情是否实时, 是否在用户交易时段, 是否允许成交)。"""
    session = session_name(now)
    fresh = quote_is_fresh(now, quote_time)
    market_live = fresh if continuous else session is not None and fresh
    window_open = in_trading_window(now)
    # 是否可交易由用户设定的时段决定；行情源是否正在报价单独用 market_live 表示。
    can_trade = window_open
    if can_trade:
        if continuous:
            text = "交易中 · 24h" if fresh else "交易时段"
        else:
            text = f"交易中 · {session}" if market_live else "交易时段"
    elif market_live:
        text = "仅查看 · 24h" if continuous else f"仅查看 · {session}"
    else:
        text = "休市"
    return text, market_live, window_open, can_trade


def market_status(now: datetime, quote_time: datetime | None) -> tuple[str, bool]:
    """兼容旧接口：返回 (行情状态, 行情是否实时)。"""
    session = session_name(now)
    if session is None:
        return "休市", False
    if quote_is_fresh(now, quote_time):
        return f"交易中 · {session}", True
    return "休市（行情延迟）", False


def current_trade_day(now: datetime) -> date:
    return trade_day_for(now)
