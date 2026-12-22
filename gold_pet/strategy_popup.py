from __future__ import annotations

import tkinter as tk
from typing import Callable

from PIL import ImageTk

from .pet_render import STRATEGY_POPUP_W, render_strategy_panel
from .state import AppSnapshot
from .ui_theme import PANEL_2


class StrategyPopup:
    """鼠标悬停小面板时弹出的策略面板。"""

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
        self._width = STRATEGY_POPUP_W
        self._height = 220
        self.canvas = tk.Canvas(
            self.window,
            width=self._width,
            height=self._height,
            bg=PANEL_2,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.canvas.pack(fill="both", expand=True)
        self._image_item = self.canvas.create_image(0, 0, anchor="nw")
        self.canvas.bind("<Button-1>", lambda _event: self.on_open_dashboard())
        self.visible = False
        self._photo: ImageTk.PhotoImage | None = None
        self._render_key: tuple | None = None

    def _key_for(self, snapshot: AppSnapshot) -> tuple:
        accounts = []
        for account in snapshot.accounts:
            accounts.append(
                (
                    account.meta.key,
                    round(account.return_5d_excess_pct, 5),
                    account.attitude,
                    account.attitude_tone,
                    tuple(trade.trade_id for trade in account.today_ops),
                )
            )
        return (
            snapshot.version,
            snapshot.quote_seq,
            snapshot.loading,
            snapshot.error,
            snapshot.data_note,
            snapshot.status_text,
            snapshot.market_live,
            snapshot.window_open,
            snapshot.can_trade,
            snapshot.current_trade_day.isoformat(),
            tuple(accounts),
        )

    def update(self, snapshot: AppSnapshot) -> None:
        key = self._key_for(snapshot)
        if key == self._render_key:
            return
        image = render_strategy_panel(snapshot)
        if image.size != (self._width, self._height):
            self._width, self._height = image.size
            self.canvas.configure(width=self._width, height=self._height)
        photo = ImageTk.PhotoImage(image=image)
        self._photo = photo
        self.canvas.itemconfigure(self._image_item, image=photo)
        self._render_key = key

    def _place(self, box_rect: tuple[int, int, int, int]) -> None:
        box_x, box_y, box_w, box_h = box_rect
        screen_w = self.window.winfo_screenwidth()
        screen_h = self.window.winfo_screenheight()
        x = box_x + box_w - self._width
        x = max(8, min(x, screen_w - self._width - 8))
        y = box_y - self._height - 10
        if y < 8:
            y = min(box_y + box_h + 10, max(8, screen_h - self._height - 8))
        self.window.geometry(f"{self._width}x{self._height}+{x}+{y}")

    def show(self, snapshot: AppSnapshot, box_rect: tuple[int, int, int, int]) -> None:
        self.update(snapshot)
        self._place(box_rect)
        if not self.visible:
            self.window.deiconify()
            self.window.lift()
            self.visible = True

    def hide(self) -> None:
        if self.visible:
            self.window.withdraw()
            self.visible = False

    def contains(self, x: int, y: int) -> bool:
        if not self.visible:
            return False
        left = self.window.winfo_rootx()
        top = self.window.winfo_rooty()
        return left <= x < left + self._width and top <= y < top + self._height

    def destroy(self) -> None:
        try:
            self.window.destroy()
        except tk.TclError:
            pass
