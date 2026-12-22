from __future__ import annotations

import logging
import tkinter as tk
from datetime import datetime
from typing import Callable

from PIL import ImageTk

from .controller import GoldPetController
from .pet_render import (
    BALL_KEY_COLOR,
    BALL_SIZE,
    WINDOW_H,
    WINDOW_W,
    render_ball,
    render_panel,
)
from .ui_theme import CN_FONT, PANEL, PANEL_2, PANEL_3, TEXT

log = logging.getLogger(__name__)


class FloatingBall:
    """始终置顶的金价悬浮球；只显示金价数字，点击展开小面板。"""

    def __init__(
        self,
        root: tk.Tk,
        controller: GoldPetController,
        *,
        on_toggle_panel: Callable[[], None],
        on_open_dashboard: Callable[[], None],
        on_exit: Callable[[], None],
        on_drag_start: Callable[[], None] | None = None,
    ):
        self.root = root
        self.controller = controller
        self.on_toggle_panel = on_toggle_panel
        self.on_open_dashboard = on_open_dashboard
        self.on_exit = on_exit
        self.on_drag_start = on_drag_start
        self._photo: ImageTk.PhotoImage | None = None
        self._image_item: int | None = None
        self._render_key: tuple | None = None
        self._render_error_logged = False
        self._drag_offset: tuple[int, int] | None = None
        self._drag_start: tuple[int, int] | None = None
        self._dragging = False
        self._drag_hook_called = False

        self.root.title("金宝 · 一级金价悬浮球")
        self.root.overrideredirect(True)
        try:
            self.root.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        self.root.configure(bg=BALL_KEY_COLOR)
        self._topmost = tk.BooleanVar(value=True)
        self._setup_window()
        self._place_bottom_right()

        self.canvas = tk.Canvas(
            self.root,
            width=BALL_SIZE,
            height=BALL_SIZE,
            bg=BALL_KEY_COLOR,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.canvas.pack(fill="both", expand=True)
        self._image_item = self.canvas.create_image(0, 0, anchor="nw")

        self.menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=PANEL,
            fg=TEXT,
            activebackground=PANEL_3,
            activeforeground=TEXT,
            bd=0,
            font=(CN_FONT, 11),
        )
        self.menu.add_command(label="打开完整策略台", command=self.on_open_dashboard)
        self.menu.add_separator()
        self.menu.add_checkbutton(label="保持在最前", variable=self._topmost, command=self._apply_topmost)
        self.menu.add_separator()
        self.menu.add_command(label="退出", command=self.on_exit)

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Button-3>", self._on_right_click)

        self._tick()

    @property
    def dragging(self) -> bool:
        return self._dragging

    def rect(self) -> tuple[int, int, int, int]:
        return (
            self.root.winfo_rootx(),
            self.root.winfo_rooty(),
            BALL_SIZE,
            BALL_SIZE,
        )

    def _setup_window(self) -> None:
        try:
            self.root.attributes("-topmost", True)
        except tk.TclError:
            pass
        try:
            self.root.attributes("-transparentcolor", BALL_KEY_COLOR)
        except tk.TclError:
            pass

    def _place_bottom_right(self) -> None:
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x = max(0, screen_w - BALL_SIZE - 22)
        y = max(0, screen_h - BALL_SIZE - 60)
        self.root.geometry(f"{BALL_SIZE}x{BALL_SIZE}+{x}+{y}")

    def _apply_topmost(self) -> None:
        try:
            self.root.attributes("-topmost", bool(self._topmost.get()))
        except tk.TclError:
            pass

    # ---------- interaction ----------
    def _on_press(self, event: tk.Event) -> None:
        self._drag_offset = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())
        self._drag_start = (event.x_root, event.y_root)
        self._dragging = False
        self._drag_hook_called = False

    def _on_motion(self, event: tk.Event) -> None:
        if self._drag_offset is None or self._drag_start is None:
            return
        dx = event.x_root - self._drag_start[0]
        dy = event.y_root - self._drag_start[1]
        if abs(dx) + abs(dy) > 3:
            self._dragging = True
        if not self._dragging:
            return
        if not self._drag_hook_called:
            self._drag_hook_called = True
            if self.on_drag_start is not None:
                self.on_drag_start()
        x = event.x_root - self._drag_offset[0]
        y = event.y_root - self._drag_offset[1]
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x = max(0, min(x, screen_w - BALL_SIZE))
        y = max(0, min(y, screen_h - BALL_SIZE))
        self.root.geometry(f"+{x}+{y}")

    def _on_release(self, _event: tk.Event) -> None:
        was_dragging = self._dragging
        self._drag_offset = None
        self._drag_start = None
        self._dragging = False
        if not was_dragging:
            self.on_toggle_panel()

    def _on_right_click(self, event: tk.Event) -> None:
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                self.menu.grab_release()
            except tk.TclError:
                pass

    # ---------- rendering ----------
    def _render_key_for(self, snapshot) -> tuple:
        quote = snapshot.quote
        return (
            snapshot.quote_seq,
            snapshot.intraday_seq,
            round(quote.price, 4) if quote and quote.price > 0 else None,
            round(quote.prev_settlement, 4) if quote and quote.prev_settlement > 0 else 0.0,
            round(quote.high, 4) if quote and quote.high > 0 else None,
            round(quote.low, 4) if quote and quote.low > 0 else None,
            snapshot.loading,
            snapshot.error,
        )

    def _tick(self) -> None:
        snapshot = self.controller.snapshot
        key = self._render_key_for(snapshot)
        if key != self._render_key:
            try:
                image = render_ball(snapshot, datetime.now())
                photo = ImageTk.PhotoImage(image=image)
                self._photo = photo
                self.canvas.itemconfigure(self._image_item, image=photo)
                self._render_key = key
                self._render_error_logged = False
            except Exception:  # noqa: BLE001
                if not self._render_error_logged:
                    log.exception("悬浮球渲染失败")
                    self._render_error_logged = True
                self._render_key = None
        try:
            self.root.after(180, self._tick)
        except tk.TclError:
            pass

    def close(self) -> None:
        try:
            self.root.destroy()
        except tk.TclError:
            pass


class DetailPanel:
    """点击悬浮球后出现的小面板；悬停看全部策略，点击进入完整策略台。"""

    def __init__(
        self,
        master: tk.Misc,
        controller: GoldPetController,
        *,
        on_open_dashboard: Callable[[], None],
    ):
        self.controller = controller
        self.on_open_dashboard = on_open_dashboard
        self.visible = False
        self._photo: ImageTk.PhotoImage | None = None
        self._image_item: int | None = None
        self._render_key: tuple | None = None
        self._render_error_logged = False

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
        self.canvas = tk.Canvas(
            self.window,
            width=WINDOW_W,
            height=WINDOW_H,
            bg=PANEL_2,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.canvas.pack(fill="both", expand=True)
        self._image_item = self.canvas.create_image(0, 0, anchor="nw")
        self.canvas.bind("<Button-1>", lambda _event: self.on_open_dashboard())
        self._tick()

    def rect(self) -> tuple[int, int, int, int]:
        return (
            self.window.winfo_rootx(),
            self.window.winfo_rooty(),
            WINDOW_W,
            WINDOW_H,
        )

    def show(self, anchor: tuple[int, int, int, int], snapshot=None) -> None:
        self._refresh(snapshot if snapshot is not None else self.controller.snapshot, force=True)
        self._place(anchor)
        if not self.visible:
            self.window.deiconify()
            self.window.lift()
            self.visible = True

    def hide(self) -> None:
        if self.visible:
            self.window.withdraw()
            self.visible = False

    def _place(self, anchor: tuple[int, int, int, int]) -> None:
        ball_x, ball_y, ball_w, ball_h = anchor
        screen_w = self.window.winfo_screenwidth()
        screen_h = self.window.winfo_screenheight()
        gap = 12
        x = ball_x + ball_w - WINDOW_W
        x = max(8, min(x, screen_w - WINDOW_W - 8))
        y = ball_y - WINDOW_H - gap
        if y < 8:
            y = ball_y + ball_h + gap
        y = max(8, min(y, screen_h - WINDOW_H - 8))
        self.window.geometry(f"{WINDOW_W}x{WINDOW_H}+{x}+{y}")

    def _render_key_for(self, snapshot) -> tuple:
        accounts = tuple(
            (
                account.meta.key,
                round(account.return_5d_excess_pct, 5),
                account.attitude,
                tuple(trade.trade_id for trade in account.today_ops),
            )
            for account in snapshot.accounts
        )
        return (
            snapshot.version,
            snapshot.quote_seq,
            snapshot.intraday_seq,
            snapshot.loading,
            snapshot.error,
            snapshot.data_note,
            snapshot.status_text,
            snapshot.market_live,
            snapshot.window_open,
            snapshot.can_trade,
            snapshot.current_trade_day.isoformat(),
            snapshot.leader_5d_key,
            snapshot.leader_5d_return_pct,
            len(snapshot.intraday_points),
            accounts,
        )

    def _refresh(self, snapshot, *, force: bool = False) -> None:
        key = self._render_key_for(snapshot)
        if not force and key == self._render_key:
            return
        try:
            image = render_panel(snapshot, datetime.now())
            photo = ImageTk.PhotoImage(image=image)
            self._photo = photo
            self.canvas.itemconfigure(self._image_item, image=photo)
            self._render_key = key
            self._render_error_logged = False
        except Exception:  # noqa: BLE001
            if not self._render_error_logged:
                log.exception("小面板渲染失败")
                self._render_error_logged = True
            self._render_key = None

    def _tick(self) -> None:
        if self.visible:
            self._refresh(self.controller.snapshot)
        try:
            self.window.after(200, self._tick)
        except tk.TclError:
            pass

    def close(self) -> None:
        try:
            self.window.destroy()
        except tk.TclError:
            pass
