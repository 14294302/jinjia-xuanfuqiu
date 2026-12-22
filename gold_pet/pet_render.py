from __future__ import annotations

import random
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .state import AccountView, AppSnapshot
from .ui_theme import (
    BG_2,
    BORDER,
    BORDER_SOFT,
    DANGER_BG,
    DIM,
    DOWN,
    GOLD,
    GOLD_SOFT,
    MUTED,
    NEUTRAL,
    PANEL_3,
    SUCCESS_BG,
    TEXT,
    TEXT_SOFT,
    UP,
    WARN_BG,
    fmt_pct,
    fmt_price,
)

# 右下角悬浮球与点击后的小面板尺寸（无边框窗口，内部按逻辑像素作画）。
BALL_SIZE = 136
BALL_KEY_COLOR = "#F1D6B5"
WINDOW_W = 360
WINDOW_H = 260
SUPERSAMPLE = 3

FONT_CN_REGULAR = Path("C:/Windows/Fonts/simhei.ttf")
FONT_CN_BOLD = Path("C:/Windows/Fonts/simhei.ttf")
FONT_NUM = Path("C:/Windows/Fonts/simhei.ttf")
FONT_NUM_BOLD = Path("C:/Windows/Fonts/simhei.ttf")
FONT_BUMP = 2


@lru_cache(maxsize=24)
def _paper_base(width: int, height: int) -> Image.Image:
    """浅奶油纸底 + 细微纸纹，让面板接近手绘稿纸。"""
    size = (int(width * SUPERSAMPLE), int(height * SUPERSAMPLE))
    image = Image.new("RGB", size, "#FFFDF8")
    noise = Image.effect_noise(size, 10).convert("L")
    noise_rgb = Image.merge("RGB", (noise, noise, noise))
    image = Image.blend(image, noise_rgb, 0.025)
    draw = ImageDraw.Draw(image)
    rng = random.Random(width * 1009 + height * 9176)
    count = max(18, int(width * height / 2200))
    for _ in range(count):
        x = rng.uniform(0, width * SUPERSAMPLE)
        y = rng.uniform(0, height * SUPERSAMPLE)
        length = rng.uniform(3, 11) * SUPERSAMPLE
        tilt = rng.uniform(-0.8, 0.8) * SUPERSAMPLE
        color = rng.choice(("#EEE5D8", "#F3EBDD", "#E8DFD2"))
        draw.line([(x, y), (x + length, y + tilt)], fill=color, width=1)
    return image


def _draw_paper_frame(d: "_D", width: float, height: float) -> None:
    d.rounded_rectangle(
        (2.2, 2.4, width - 2.2, height - 1.2),
        11,
        outline="#E9E0D2",
        width=1.0,
    )
    d.rounded_rectangle(
        (1.0, 1.0, width - 1.0, height - 1.0),
        11,
        outline=BORDER,
        width=1.1,
    )
    d.line([(14, 1.4), (width - 14, 1.4)], fill=GOLD, width=1.3)


@lru_cache(maxsize=128)
def _font(size: int, weight: str = "normal", numeric: bool = False) -> ImageFont.FreeTypeFont:
    pixel = int(round((size + FONT_BUMP) * SUPERSAMPLE))
    if numeric:
        choices = [FONT_NUM_BOLD, FONT_NUM, FONT_CN_BOLD, FONT_CN_REGULAR]
    elif weight == "bold":
        choices = [FONT_CN_BOLD, FONT_CN_REGULAR]
    else:
        choices = [FONT_CN_REGULAR, FONT_CN_BOLD]
    for path in choices:
        if path.exists():
            return ImageFont.truetype(str(path), pixel)
    return ImageFont.load_default()


class _D:
    """按逻辑像素作画，内部自动乘超采样倍率。"""

    def __init__(self, image: Image.Image):
        self.image = image
        self.draw = ImageDraw.Draw(image)
        self.s = SUPERSAMPLE

    def _xy(self, x: float, y: float) -> tuple[int, int]:
        return (int(round(x * self.s)), int(round(y * self.s)))

    def rounded_rectangle(
        self,
        box: tuple[float, float, float, float],
        radius: float,
        *,
        fill: str | None = None,
        outline: str | None = None,
        width: float = 1.0,
    ) -> None:
        x0, y0, x1, y1 = box
        self.draw.rounded_rectangle(
            (int(x0 * self.s), int(y0 * self.s), int(x1 * self.s), int(y1 * self.s)),
            radius=int(round(radius * self.s)),
            fill=fill,
            outline=outline,
            width=max(1, int(round(width * self.s))),
        )

    def rect(
        self,
        box: tuple[float, float, float, float],
        *,
        fill: str | None = None,
        outline: str | None = None,
        width: float = 1.0,
    ) -> None:
        x0, y0, x1, y1 = box
        self.draw.rectangle(
            (int(x0 * self.s), int(y0 * self.s), int(x1 * self.s), int(y1 * self.s)),
            fill=fill,
            outline=outline,
            width=max(1, int(round(width * self.s))),
        )

    def ellipse(
        self,
        box: tuple[float, float, float, float],
        *,
        fill: str | None = None,
        outline: str | None = None,
        width: float = 1.0,
    ) -> None:
        x0, y0, x1, y1 = box
        self.draw.ellipse(
            (int(x0 * self.s), int(y0 * self.s), int(x1 * self.s), int(y1 * self.s)),
            fill=fill,
            outline=outline,
            width=max(1, int(round(width * self.s))),
        )

    def polygon(self, points: list[tuple[float, float]], *, fill: str) -> None:
        self.draw.polygon([self._xy(x, y) for x, y in points], fill=fill)

    def line(
        self,
        points: list[tuple[float, float]],
        *,
        fill: str,
        width: float = 1.0,
        joint: str | None = None,
    ) -> None:
        self.draw.line(
            [self._xy(x, y) for x, y in points],
            fill=fill,
            width=max(1, int(round(width * self.s))),
            joint=joint,
        )

    def text(
        self,
        xy: tuple[float, float],
        text: str,
        *,
        font: ImageFont.FreeTypeFont,
        fill: str,
        anchor: str = "la",
    ) -> None:
        self.draw.text(self._xy(*xy), text, font=font, fill=fill, anchor=anchor)

    def width(self, text: str, font: ImageFont.FreeTypeFont) -> float:
        return self.draw.textlength(text, font=font) / self.s


def _fit_text(d: _D, text: str, font: ImageFont.FreeTypeFont, max_width: float) -> str:
    if d.width(text, font) <= max_width:
        return text
    trimmed = text
    while len(trimmed) > 1 and d.width(trimmed + "…", font) > max_width:
        trimmed = trimmed[:-1]
    return trimmed + "…"


def _change_color(change_pct: float) -> str:
    if abs(change_pct) < 0.005:
        return NEUTRAL
    return UP if change_pct > 0 else DOWN


def _status_chip(snapshot: AppSnapshot) -> tuple[str, str, str]:
    if snapshot.loading:
        return "加载中", WARN_BG, GOLD
    if not snapshot.accounts:
        return "离线", DANGER_BG, UP
    if snapshot.error:
        return "延迟", DANGER_BG, UP
    if snapshot.data_note.startswith("缓存"):
        return "缓存", WARN_BG, GOLD
    if snapshot.can_trade:
        return ("交易中" if snapshot.market_live else "交易时段"), SUCCESS_BG, DOWN
    if snapshot.market_live:
        return "仅查看", WARN_BG, GOLD
    return "休市", PANEL_3, MUTED


def _attitude_colors(tone: str) -> tuple[str, str]:
    if tone == "up":
        return DANGER_BG, UP
    if tone == "down":
        return SUCCESS_BG, DOWN
    return PANEL_3, MUTED


def _draw_status_chip(d: _D, snapshot: AppSnapshot, width: float, y0: float = 8.0) -> None:
    text, bg, fg = _status_chip(snapshot)
    font = _font(8.2, "bold")
    chip_w = max(40.0, d.width(text, font) + 14)
    x1 = width - 14
    x0 = x1 - chip_w
    d.rounded_rectangle((x0, y0, x1, y0 + 20), 10, fill=bg)
    d.text(((x0 + x1) / 2, y0 + 10), text, font=font, fill=fg, anchor="mm")


def _draw_dashed_line(
    d: _D, x0: float, x1: float, y: float, color: str, *, dash: float = 4.0, gap: float = 3.0
) -> None:
    x = x0
    while x < x1:
        d.line([(x, y), (min(x + dash, x1), y)], fill=color, width=1)
        x += dash + gap


def _op_text(trade) -> str:
    word = "买" if trade.side == "BUY" else "卖"
    return f"{trade.ts.strftime('%H:%M')} {word} {trade.grams}g @{trade.price:.2f}"


def _wrap_ops(
    d: _D,
    ops: tuple,
    font: ImageFont.FreeTypeFont,
    max_width: float,
    *,
    gap: float = 5.0,
) -> list[list[tuple[str, float, str]]]:
    rows: list[list[tuple[str, float, str]]] = []
    current: list[tuple[str, float, str]] = []
    current_w = 0.0
    for trade in ops:
        text = _op_text(trade)
        chip_w = d.width(text, font) + 10.0
        if current and current_w + gap + chip_w > max_width:
            rows.append(current)
            current = []
            current_w = 0.0
        if current:
            current_w += gap
        current.append((text, chip_w, trade.side))
        current_w += chip_w
    if current:
        rows.append(current)
    return rows


def _draw_ops_rows(
    d: _D,
    rows: list[list[tuple[str, float, str]]],
    x: float,
    y: float,
    font: ImageFont.FreeTypeFont,
    *,
    chip_h: float = 20.0,
    gap: float = 5.0,
    row_gap: float = 4.0,
) -> float:
    cy = y
    for row in rows:
        cx = x
        for text, chip_w, side in row:
            bg = DANGER_BG if side == "BUY" else SUCCESS_BG
            fg = UP if side == "BUY" else DOWN
            d.rounded_rectangle((cx, cy, cx + chip_w, cy + chip_h), 5, fill=bg)
            d.text((cx + chip_w / 2, cy + chip_h / 2), text, font=font, fill=fg, anchor="mm")
            cx += chip_w + gap
        cy += chip_h + row_gap
    return cy


def _draw_attitude_pill(
    d: _D,
    text: str,
    tone: str,
    x: float,
    y_center: float,
    font: ImageFont.FreeTypeFont,
    *,
    height: float = 18.0,
    padding: float = 10.0,
) -> float:
    bg, fg = _attitude_colors(tone)
    width = d.width(text, font) + padding
    d.rounded_rectangle((x, y_center - height / 2, x + width, y_center + height / 2), 8, fill=bg)
    d.text((x + width / 2, y_center), text, font=font, fill=fg, anchor="mm")
    return width


def _draw_intraday_chart(d: _D, snapshot: AppSnapshot) -> None:
    x0, y0, x1, y1 = 12.0, 64.0, WINDOW_W - 12.0, 116.0
    d.rounded_rectangle((x0, y0, x1, y1), 8, fill="#FCF8F0", outline=BORDER_SOFT, width=1)
    px0, py0, px1, py1 = x0 + 38, y0 + 8, x1 - 8, y1 - 9
    midnight = snapshot.now.replace(hour=0, minute=0, second=0, microsecond=0)

    points = sorted(snapshot.intraday_points, key=lambda point: point.ts)
    quote = snapshot.quote
    prev = quote.prev_settlement if quote and quote.prev_settlement > 0 else None

    prices = [point.price for point in points]
    if not prices:
        if prev is None:
            d.text(
                ((x0 + x1) / 2, (y0 + y1) / 2),
                "今日暂无金价采样",
                font=_font(9.0),
                fill=DIM,
                anchor="mm",
            )
            return
        prices = [prev]
    if prev is not None:
        prices.append(prev)

    low, high = min(prices), max(prices)
    if high - low < 0.20:
        mid = (high + low) / 2
        low, high = mid - 0.10, mid + 0.10
    tick_low, tick_high = low, high
    tick_mid = (tick_low + tick_high) / 2
    padding = (high - low) * 0.12
    low, high = low - padding, high + padding

    def y_of(price: float) -> float:
        return py1 - (price - low) / (high - low) * (py1 - py0)

    d.line([(px0, py0), (px0, py1)], fill="#E9DFD0", width=1)
    tick_font = _font(6.8)
    for value in (tick_low, tick_mid, tick_high):
        tick_y = y_of(value)
        _draw_dashed_line(d, px0, px1, tick_y, "#EAE0D1", dash=3, gap=3)
        d.line([(px0 - 3, tick_y), (px0, tick_y)], fill="#D8C69C", width=1)
        d.text(
            (px0 - 6, tick_y),
            f"{value:.2f}",
            font=tick_font,
            fill=MUTED,
            anchor="rm",
        )
    if prev is not None and low <= prev <= high:
        _draw_dashed_line(d, px0, px1, y_of(prev), "#D8C69C", dash=3, gap=3)

    if points:
        display = points
        if len(display) > 600:
            step = max(1, len(display) // 600)
            display = display[::step]
            if display[-1].ts != points[-1].ts:
                display.append(points[-1])
        mapped: list[tuple[float, float]] = []
        for point in display:
            fraction = (point.ts - midnight).total_seconds() / 86400.0
            x = px0 + max(0.0, min(1.0, fraction)) * (px1 - px0)
            mapped.append((x, y_of(point.price)))
        if len(mapped) >= 2:
            fill_points = mapped + [(mapped[-1][0], py1), (mapped[0][0], py1)]
            d.polygon(fill_points, fill="#FBF3E3")
            d.line(mapped, fill=GOLD, width=1.8, joint="curve")
        else:
            d.ellipse(
                (mapped[0][0] - 2.2, mapped[0][1] - 2.2, mapped[0][0] + 2.2, mapped[0][1] + 2.2),
                fill=GOLD,
            )
        last_x, last_y = mapped[-1]
        d.ellipse(
            (last_x - 2.6, last_y - 2.6, last_x + 2.6, last_y + 2.6),
            fill=GOLD,
            outline="#FFFFFF",
            width=1.2,
        )

    label_y = y1 + 4
    label_font = _font(6.8)
    for hour in (0, 6, 12, 18, 24):
        x = px0 + (px1 - px0) * hour / 24.0
        anchor = "la" if hour == 0 else "ra" if hour == 24 else "ma"
        d.text((x, label_y), f"{hour:02d}:00", font=label_font, fill=DIM, anchor=anchor)


def _leader_5d(snapshot: AppSnapshot) -> AccountView | None:
    if snapshot.leader_5d_key:
        account = snapshot.account(snapshot.leader_5d_key)
        if account is not None:
            return account
    if not snapshot.accounts:
        return None
    return max(snapshot.accounts, key=lambda account: account.return_5d_excess_pct)


def render_panel(snapshot: AppSnapshot, now: datetime | None = None) -> Image.Image:
    image = _paper_base(WINDOW_W, WINDOW_H).copy()
    d = _D(image)
    _draw_paper_frame(d, WINDOW_W, WINDOW_H)

    header_font = _font(9.4, "bold")
    tiny_font = _font(7.8)
    price_font = _font(25, numeric=True)
    change_font = _font(10.2, "bold", numeric=True)
    leader_font = _font(9.6, "bold")
    op_font = _font(7.8)
    footer_font = _font(7.2)

    d.ellipse((14, 13, 22, 21), fill=GOLD)
    d.ellipse((16.2, 15.2, 19.8, 18.8), fill=GOLD_SOFT)
    name = (
        snapshot.quote.name
        if snapshot.quote is not None and snapshot.quote.name
        else str(snapshot.config.get("display_name", "沪金主连"))
    )
    d.text((28, 8), name, font=header_font, fill=TEXT, anchor="la")
    _draw_status_chip(d, snapshot, WINDOW_W)

    quote = snapshot.quote
    price = quote.price if quote else None
    change_pct = quote.change_pct if quote else 0.0
    d.text((14, 23), fmt_price(price), font=price_font, fill=TEXT, anchor="la")
    if quote:
        change_text = fmt_pct(change_pct)
        pill_w = max(52.0, d.width(change_text, change_font) + 14)
        pill_x1 = WINDOW_W - 13
        pill_x0 = pill_x1 - pill_w
        pill_bg = DANGER_BG if change_pct > 0 else SUCCESS_BG if change_pct < 0 else PANEL_3
        d.rounded_rectangle((pill_x0, 28, pill_x1, 47), 9, fill=pill_bg)
        d.text(
            ((pill_x0 + pill_x1) / 2, 37.5),
            change_text,
            font=change_font,
            fill=_change_color(change_pct),
            anchor="mm",
        )
    else:
        d.text((14, 58), "等待实时行情…" if snapshot.loading else "行情暂不可用", font=tiny_font, fill=DIM)

    _draw_intraday_chart(d, snapshot)

    leader = _leader_5d(snapshot)
    card_top, card_bottom = 136.0, 168.0
    d.rounded_rectangle(
        (12, card_top, WINDOW_W - 12, card_bottom),
        8,
        fill="#FBF7EE",
        outline=BORDER_SOFT,
        width=1,
    )
    d.rounded_rectangle((15, card_top + 7, 18, card_bottom - 7), 1.5, fill=GOLD)
    if leader is not None:
        d.ellipse((26, 145, 40, 159), fill=GOLD)
        d.text((33, 152), "1", font=_font(7.6, "bold", numeric=True), fill="#FFFFFF", anchor="mm")
        d.text((46, 152), leader.meta.name, font=leader_font, fill=TEXT, anchor="lm")
        att_text, att_tone = leader.attitude, leader.attitude_tone
        att_x = 46 + d.width(leader.meta.name, leader_font) + 6
        _draw_attitude_pill(
            d, att_text, att_tone, att_x, 152, _font(7.2, "bold"), height=14, padding=7
        )
        return_color = (
            UP
            if leader.return_5d_excess_pct > 0.0001
            else DOWN
            if leader.return_5d_excess_pct < -0.0001
            else NEUTRAL
        )
        d.text(
            (WINDOW_W - 20, 152),
            f"5日超额 {fmt_pct(leader.return_5d_excess_pct)}",
            font=_font(9.0, "bold"),
            fill=return_color,
            anchor="rm",
        )
    else:
        d.text((26, 152), "策略加载中" if snapshot.loading else "等待策略数据", font=leader_font, fill=MUTED, anchor="lm")

    d.text((14, 176), "今日操作", font=_font(8.0, "bold"), fill=TEXT_SOFT, anchor="la")
    if leader is None:
        d.text((14, 195), "等待数据", font=tiny_font, fill=DIM, anchor="la")
    else:
        rows = _wrap_ops(d, leader.today_ops, op_font, WINDOW_W - 28)
        if rows:
            _draw_ops_rows(d, rows, 14, 189, op_font, chip_h=18, gap=4, row_gap=3)
        else:
            d.text((14, 195), "今日暂无操作", font=tiny_font, fill=MUTED, anchor="la")

    footer = "二级 小面板 · 悬停三级 · 点击四级" if snapshot.accounts else "正在加载策略…"
    d.text(
        (14, WINDOW_H - 18),
        _fit_text(d, footer, footer_font, WINDOW_W - 28),
        font=footer_font,
        fill=DIM,
        anchor="la",
    )
    return image.resize((WINDOW_W, WINDOW_H), Image.Resampling.LANCZOS)


# 兼容旧调用名
render_pet = render_panel


def _ball_day_extremes(snapshot: AppSnapshot) -> tuple[float | None, float | None]:
    quote = snapshot.quote
    if quote is not None:
        high = quote.high if quote.high > 0 else None
        low = quote.low if quote.low > 0 else None
        if high is not None and low is not None:
            return (high, low) if high >= low else (low, high)
    prices = [
        point.price
        for point in snapshot.intraday_points
        if point.price > 0
    ]
    if quote is not None and quote.price > 0:
        prices.append(quote.price)
    if not prices:
        if quote is None:
            return None, None
        return (quote.high if quote.high > 0 else None), (quote.low if quote.low > 0 else None)
    return max(prices), min(prices)


def render_ball(snapshot: AppSnapshot, now: datetime | None = None) -> Image.Image:
    """右下角悬浮球：显示现价、当日最高和当日最低，圆外使用透明色键。"""
    size = BALL_SIZE
    canvas = Image.new("RGB", (size * SUPERSAMPLE, size * SUPERSAMPLE), BALL_KEY_COLOR)
    paper = _paper_base(size, size)
    mask = Image.new("L", canvas.size, 0)
    mask_draw = ImageDraw.Draw(mask)
    inset = 2.4
    mask_draw.ellipse(
        (
            int(inset * SUPERSAMPLE),
            int(inset * SUPERSAMPLE),
            int((size - inset) * SUPERSAMPLE),
            int((size - inset) * SUPERSAMPLE),
        ),
        fill=255,
    )
    canvas.paste(paper, (0, 0), mask)
    draw = _D(canvas)
    draw.ellipse((2.8, 2.8, size - 2.8, size - 2.8), outline=GOLD, width=1.4)
    draw.ellipse((4.8, 4.8, size - 4.8, size - 4.8), outline=BORDER_SOFT, width=0.9)

    quote = snapshot.quote
    if quote is None or quote.price <= 0:
        text = "--"
        color = DIM
    else:
        text = fmt_price(quote.price)
        prev = quote.prev_settlement
        if prev > 0 and quote.price > prev + 0.004:
            color = UP
        elif prev > 0 and quote.price < prev - 0.004:
            color = DOWN
        else:
            color = TEXT
    max_width = size - 36
    font = _font(26, "bold", numeric=True)
    for candidate in range(26, 11, -1):
        font = _font(candidate, "bold", numeric=True)
        if draw.width(text, font) <= max_width:
            break
    draw.text((size / 2, size / 2 + 1), text, font=font, fill=color, anchor="mm")

    high, low = _ball_day_extremes(snapshot)
    label_font = _font(7.4)
    for label, value, y in (
        ("高", high, size * 0.205),
        ("低", low, size * 0.795),
    ):
        value_text = fmt_price(value) if value is not None else "--"
        value_font = _font(11.0, numeric=False)
        for candidate in range(11, 7, -1):
            value_font = _font(candidate, numeric=False)
            total = (
                draw.width(label, label_font)
                + 3.0
                + draw.width(value_text, value_font)
            )
            if total <= max_width:
                break
        total = draw.width(label, label_font) + 3.0 + draw.width(value_text, value_font)
        start_x = size / 2 - total / 2
        draw.text((start_x, y), label, font=label_font, fill=DIM, anchor="lm")
        draw.text(
            (start_x + draw.width(label, label_font) + 3.0, y),
            value_text,
            font=value_font,
            fill=TEXT_SOFT,
            anchor="lm",
        )
    return canvas.resize((size, size), Image.Resampling.LANCZOS)


STRATEGY_POPUP_W = 470
OP_FONT = _font(7.9)
HEADER_H = 68.0
ROW_TOP_PAD = 7.0
ROW_TOP_LINE_H = 20.0
ROW_GAP = 2.0
CHIP_H = 21.0
CHIP_ROW_GAP = 3.0
ROW_BOTTOM_PAD = 6.0
NO_OPS_H = 20.0
ROW_SIDE = 12.0


def _row_height(rows: list[list[tuple[str, float, str]]]) -> float:
    if rows:
        body = len(rows) * CHIP_H + (len(rows) - 1) * CHIP_ROW_GAP
    else:
        body = NO_OPS_H
    return ROW_TOP_PAD + ROW_TOP_LINE_H + ROW_GAP + body + ROW_BOTTOM_PAD


def _popup_layout(snapshot: AppSnapshot, d: _D) -> tuple[list[AccountView], list[list[list[tuple[str, float, str]]]], float]:
    accounts = sorted(
        snapshot.accounts, key=lambda account: account.return_5d_excess_pct, reverse=True
    )
    rows_per_account: list[list[list[tuple[str, float, str]]]] = []
    height = HEADER_H
    for account in accounts:
        rows = _wrap_ops(d, account.today_ops, OP_FONT, STRATEGY_POPUP_W - 38 - 20)
        rows_per_account.append(rows)
        height += _row_height(rows)
    height += 8
    return accounts, rows_per_account, height


def render_strategy_panel(snapshot: AppSnapshot) -> Image.Image:
    d_probe = _D(Image.new("RGB", (STRATEGY_POPUP_W * SUPERSAMPLE, 8), BG_2))
    accounts, rows_per_account, height = _popup_layout(snapshot, d_probe)
    width = STRATEGY_POPUP_W
    height_px = int(round(height))
    image = _paper_base(width, height_px).copy()
    d = _D(image)
    _draw_paper_frame(d, width, height)

    count = len(snapshot.accounts)
    count_text = "一二三四五六七八九十"[count - 1] if 1 <= count <= 10 else str(count)
    d.text((14, 8), f"{count_text}位投资大师", font=_font(12.0, "bold"), fill=TEXT, anchor="la")
    d.text((14, 30), "三级 · 按近5日超额收益排序", font=_font(8.0), fill=MUTED, anchor="la")
    if snapshot.neural_prediction_pct is None:
        forecast = "NN 预测：模型未加载"
    else:
        forecast = (
            f"NN 预测 {snapshot.neural_prediction_day.strftime('%m-%d') if snapshot.neural_prediction_day else '--'}"
            f" {fmt_pct(snapshot.neural_prediction_pct)} · 训练截至 "
            f"{snapshot.neural_model_train_end or '未知'} · 阈值 {snapshot.neural_threshold_pct:.2f}%"
        )
    d.text(
        (14, 44),
        _fit_text(d, forecast, _font(7.0), width - 28),
        font=_font(7.0),
        fill=DIM,
        anchor="la",
    )
    _draw_status_chip(d, snapshot, width, y0=8)
    _draw_dashed_line(d, 14, width - 14, 60, BORDER_SOFT, dash=3, gap=4)

    if not snapshot.accounts:
        message = "正在加载策略…" if snapshot.loading else "策略数据暂不可用"
        d.text((width / 2, 100), message, font=_font(10.2), fill=MUTED, anchor="mm")
    else:
        y = HEADER_H
        ret_font = _font(10.6, "bold", numeric=True)
        name_font = _font(9.9, "bold")
        att_font = _font(7.5, "bold")
        for index, account in enumerate(accounts):
            rows = rows_per_account[index]
            row_h = _row_height(rows)
            center_y = y + ROW_TOP_PAD + ROW_TOP_LINE_H / 2
            rank = index + 1
            if rank == 1:
                d.ellipse((18, center_y - 8, 34, center_y + 8), fill=GOLD)
                rank_fill = "#FFFFFF"
            else:
                d.ellipse((18, center_y - 8, 34, center_y + 8), fill=PANEL_3)
                rank_fill = MUTED
            d.text(
                (26, center_y),
                str(rank),
                font=_font(8.1, "bold", numeric=True),
                fill=rank_fill,
                anchor="mm",
            )
            name_x = 40.0
            d.text((name_x, center_y), account.meta.name, font=name_font, fill=TEXT, anchor="lm")
            att_x = name_x + d.width(account.meta.name, name_font) + 6
            _draw_attitude_pill(
                d,
                account.attitude,
                account.attitude_tone,
                att_x,
                center_y,
                att_font,
                height=15,
                padding=8,
            )
            ret_color = (
                UP
                if account.return_5d_excess_pct > 0.0001
                else DOWN
                if account.return_5d_excess_pct < -0.0001
                else NEUTRAL
            )
            d.text(
                (width - 20, center_y),
                fmt_pct(account.return_5d_excess_pct),
                font=ret_font,
                fill=ret_color,
                anchor="rm",
            )

            ops_y = y + ROW_TOP_PAD + ROW_TOP_LINE_H + ROW_GAP
            if rows:
                _draw_ops_rows(
                    d,
                    rows,
                    40,
                    ops_y,
                    OP_FONT,
                    chip_h=CHIP_H,
                    gap=4,
                    row_gap=CHIP_ROW_GAP,
                )
            else:
                d.text(
                    (40, ops_y + NO_OPS_H / 2),
                    "今日无操作",
                    font=_font(7.9),
                    fill=DIM,
                    anchor="lm",
                )
            y += row_h
            if index < len(accounts) - 1:
                _draw_dashed_line(d, 14, width - 14, y, BORDER_SOFT, dash=3, gap=4)

    return image.resize((width, height_px), Image.Resampling.LANCZOS)
