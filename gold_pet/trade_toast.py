from __future__ import annotations

import tkinter as tk
from collections import deque
from typing import Callable

from .models import Trade
from .ui_theme import BORDER, CN_FONT, DOWN, MUTED, NUM_FONT, PANEL_2, TEXT, UP, side_label


class TradeToast:
    """策略执行买卖时，在小面板或悬浮球上方弹出的成交提醒。"""

    def __init__(self, master: tk.Misc, *, on_open_dashboard: Callable[[], None]):
        self.on_open_dashboard = on_open_dashboard
        self.window = tk.Toplevel(master)
        self.window.withdraw()
        self.window.overrideredirect(True)
        try:
            self.window.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        self.window.configure(bg=PANEL_2)
        try:
            self.window.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.frame = tk.Frame(
            self.window,
            bg=PANEL_2,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        self.frame.pack(fill="both", expand=True)
        self.frame.bind("<Button-1>", lambda _event: self.on_open_dashboard())

        self.header = tk.Frame(self.frame, bg=PANEL_2)
        self.header.pack(fill="x", padx=14, pady=(10, 2))
        self.title = tk.Label(
            self.header,
            text="成交提醒 · 模拟",
            bg=PANEL_2,
            fg=MUTED,
            font=(CN_FONT, 10),
        )
        self.title.pack(side="left")
        self.when = tk.Label(
            self.header,
            text="",
            bg=PANEL_2,
            fg=MUTED,
            font=(CN_FONT, 10),
        )
        self.when.pack(side="right")

        self.main_row = tk.Frame(self.frame, bg=PANEL_2)
        self.main_row.pack(fill="x", padx=14, pady=(0, 2))
        self.action = tk.Label(
            self.main_row,
            text="",
            bg=PANEL_2,
            fg=TEXT,
            font=(CN_FONT, 14, "bold"),
        )
        self.action.pack(side="left")
        self.price = tk.Label(
            self.main_row,
            text="",
            bg=PANEL_2,
            fg=TEXT,
            font=(NUM_FONT, 13, "bold"),
        )
        self.price.pack(side="left", padx=(10, 0))

        self.detail = tk.Label(
            self.frame,
            text="",
            bg=PANEL_2,
            fg=MUTED,
            font=(CN_FONT, 10),
            anchor="w",
        )
        self.detail.pack(fill="x", padx=14, pady=(0, 9))

        for widget in (
            self.title,
            self.when,
            self.main_row,
            self.action,
            self.price,
            self.detail,
        ):
            widget.bind("<Button-1>", lambda _event: self.on_open_dashboard())

        self._queue: deque[tuple[Trade, str, int, int, int, int, int]] = deque()
        self._active = False
        self._after_id: str | None = None
        self._anchor = (0, 0, 360, 276)

    def enqueue(
        self,
        trade: Trade,
        strategy_name: str,
        buys_today: int,
        sells_today: int,
        max_buys: int,
        max_sells: int,
        max_position: int,
        *,
        anchor: tuple[int, int, int, int],
    ) -> None:
        self._anchor = anchor
        self._queue.append(
            (
                trade,
                strategy_name,
                buys_today,
                sells_today,
                max_buys,
                max_sells,
                max_position,
            )
        )
        if not self._active:
            self._show_next()

    def _show_next(self) -> None:
        if not self._queue:
            self._active = False
            return
        (
            trade,
            strategy_name,
            buys_today,
            sells_today,
            max_buys,
            max_sells,
            max_position,
        ) = self._queue.popleft()
        color = UP if trade.side == "BUY" else DOWN
        self.frame.configure(highlightbackground=color, highlightcolor=color)
        self.when.configure(text=f"{trade.ts.strftime('%H:%M')} 收盘成交")
        self.action.configure(
            text=f"{strategy_name} {side_label(trade.side)}",
            fg=color,
        )
        self.price.configure(text=f"{trade.grams}g @{trade.price:.2f}")
        fee_text = f" · 手续费 ¥{trade.fee:.2f}" if trade.side == "SELL" else ""
        self.detail.configure(
            text=(
                f"今日 买{buys_today}/{max_buys} · 卖{sells_today}/{max_sells}"
                f" · 持仓 {trade.position_after}/{max_position}g"
                f"{fee_text}"
            )
        )
        self.window.update_idletasks()
        width = 360
        height = max(86, self.frame.winfo_reqheight())
        box_x, box_y, box_w, box_h = self._anchor
        screen_w = self.window.winfo_screenwidth()
        screen_h = self.window.winfo_screenheight()
        x = box_x + box_w - width
        x = max(8, min(x, screen_w - width - 8))
        y = box_y - height - 10
        if y < 8:
            y = min(box_y + box_h + 10, max(8, screen_h - height - 8))
        self.window.geometry(f"{width}x{height}+{x}+{y}")
        self.window.deiconify()
        self.window.lift()
        self._active = True
        self._after_id = self.window.after(9000, self._on_timeout)

    def _on_timeout(self) -> None:
        self._after_id = None
        self.window.withdraw()
        self._active = False
        if self._queue:
            self._show_next()

    def close(self) -> None:
        if self._after_id is not None:
            try:
                self.window.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        try:
            self.window.destroy()
        except tk.TclError:
            pass
