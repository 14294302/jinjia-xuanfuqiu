from __future__ import annotations

from datetime import datetime
from typing import Any

# 奶油纸底、低饱和红绿的日漫手绘配色。
BG = "#FAF6EE"
BG_2 = "#FFFDF8"
PANEL = "#FFFDF8"
PANEL_2 = "#FFFDF8"
PANEL_3 = "#F3ECDF"
BORDER = "#D8CDBD"
BORDER_SOFT = "#ECE3D5"
TEXT = "#4A4037"
TEXT_SOFT = "#6D5F52"
MUTED = "#988A7A"
DIM = "#B7AA99"
GOLD = "#B59A63"
GOLD_SOFT = "#F1E5CA"
UP = "#B66C6C"  # 低饱和红：上涨 / 买入 / 正收益
DOWN = "#6E917C"  # 低饱和绿：下跌 / 卖出 / 负收益
NEUTRAL = "#988A7A"
BLUE = "#849EB5"
PURPLE = "#A38CB5"
ORANGE = "#C19876"
DANGER_BG = "#F7E8E3"
SUCCESS_BG = "#E8F0E7"
WARN_BG = "#F5ECD9"

CN_FONT = "黑体"
NUM_FONT = "黑体"
FONT_BUMP = 2


def tk_font(size: int, weight: str = "normal", *, numeric: bool = False) -> tuple[str, int, str]:
    return (NUM_FONT if numeric else CN_FONT, size + FONT_BUMP, weight)


def fmt_price(value: float | None) -> str:
    if value is None:
        return "--"
    return f"{value:,.2f}"


def fmt_money(value: float | None, *, signed: bool = False) -> str:
    if value is None:
        return "--"
    if signed:
        sign = "+" if value > 0.0001 else "-" if value < -0.0001 else ""
        return f"{sign}¥{abs(value):,.2f}"
    return f"-¥{abs(value):,.2f}" if value < 0 else f"¥{value:,.2f}"


def fmt_pct(value: float | None, *, signed: bool = True) -> str:
    if value is None:
        return "--"
    if abs(value) < 0.0005:
        value = 0.0
    return f"{value:+.2f}%" if signed else f"{value:.2f}%"


def pnl_color(value: float | None) -> str:
    if value is None or abs(value) < 0.0001:
        return NEUTRAL
    return UP if value > 0 else DOWN


def side_color(side: str) -> str:
    if side == "BUY":
        return UP
    if side == "SELL":
        return DOWN
    return NEUTRAL


def side_label(side: str) -> str:
    return {"BUY": "买入", "SELL": "卖出", "HOLD": "观望"}.get(side, side)


def fmt_clock(value: datetime | None, *, seconds: bool = True) -> str:
    if value is None:
        return "--:--:--" if seconds else "--:--"
    return value.strftime("%H:%M:%S" if seconds else "%H:%M")


def fmt_datetime(value: datetime | None) -> str:
    if value is None:
        return "--"
    return value.strftime("%m-%d %H:%M")


def pingfang_placeholder() -> Any:
    return None
