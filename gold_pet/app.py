from __future__ import annotations

import ctypes
import logging
import time
import tkinter as tk
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler

from . import __version__
from .config import load_config, log_dir, project_root
from .controller import GoldPetController
from .dashboard import Dashboard
from .pet_window import DetailPanel, FloatingBall
from .strategy_popup import StrategyPopup
from .trade_toast import TradeToast
from .ui_theme import UP, side_label

log = logging.getLogger(__name__)


def setup_logging() -> None:
    logger = logging.getLogger()
    if logger.handlers:
        return
    logger.setLevel(logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    try:
        handler: logging.Handler = RotatingFileHandler(
            log_dir() / "gold_pet.log",
            maxBytes=1_500_000,
            backupCount=3,
            encoding="utf-8",
        )
    except OSError:
        handler = logging.StreamHandler()
    handler.setFormatter(formatter)
    logger.addHandler(handler)


class GoldPetApplication:
    def __init__(self) -> None:
        self.config = load_config()
        self.root = tk.Tk()
        self.root.title("金宝 · 黄金日内助手")
        icon_path = project_root() / "assets" / "icon.ico"
        if icon_path.exists():
            try:
                self.root.iconbitmap(str(icon_path))
            except tk.TclError:
                pass
        self.controller = GoldPetController(self.config)
        self.dashboard: Dashboard | None = None
        self.pet = FloatingBall(
            self.root,
            self.controller,
            on_toggle_panel=self.toggle_panel,
            on_open_dashboard=self.open_dashboard,
            on_exit=self.quit,
            on_drag_start=self._collapse_panel,
        )
        self.panel = DetailPanel(
            self.root,
            self.controller,
            on_open_dashboard=self.open_dashboard,
        )
        self.strategy_popup = StrategyPopup(self.root, on_open_dashboard=self.open_dashboard)
        self.trade_toast = TradeToast(self.root, on_open_dashboard=self.open_dashboard)
        self._hover_hide_at: float | None = None
        self._mouse_was_down = False
        self._started_at = datetime.now()
        self._seen_trades: set[tuple] = set()
        self.root.report_callback_exception = self._report_callback_exception
        self.controller.start()
        log.info("金宝已启动，版本 %s，配置 %s", __version__, self.config)
        self.root.after(100, self._ui_tick)

    # ---------- windows ----------
    def open_dashboard(self) -> None:
        self._collapse_panel()
        if self.dashboard is None or not self.dashboard.winfo_exists():
            self.dashboard = Dashboard(self.root, self.controller, self.config)
        self.dashboard.show()

    def toggle_panel(self) -> None:
        """点击悬浮球：展开或收起当前小面板。"""
        if self.panel.visible:
            self._collapse_panel()
            return
        self.strategy_popup.hide()
        self.panel.show(self.pet.rect(), self.controller.snapshot)

    def _collapse_panel(self) -> None:
        self.panel.hide()
        self.strategy_popup.hide()
        self._hover_hide_at = None

    def _dashboard_visible(self) -> bool:
        return bool(
            self.dashboard is not None
            and self.dashboard.winfo_exists()
            and self.dashboard.winfo_viewable()
        )

    def _anchor_rect(self) -> tuple[int, int, int, int]:
        return self.panel.rect() if self.panel.visible else self.pet.rect()

    @staticmethod
    def _inside(pointer_x: int, pointer_y: int, rect: tuple[int, int, int, int]) -> bool:
        x, y, width, height = rect
        return x <= pointer_x < x + width and y <= pointer_y < y + height

    # ---------- hover / alerts ----------
    def _ui_tick(self) -> None:
        try:
            self._check_outside_click()
            self._process_trade_alerts()
            self._update_hover()
        except Exception:  # noqa: BLE001
            log.exception("悬停或成交提醒处理异常")
        finally:
            try:
                self.root.after(100, self._ui_tick)
            except tk.TclError:
                pass

    def _check_outside_click(self) -> None:
        """小面板打开时，点击面板、悬浮球、策略弹层以外的位置自动收起。"""
        pressed = bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
        was_down = self._mouse_was_down
        self._mouse_was_down = pressed
        if not pressed or was_down or not self.panel.visible or self.pet.dragging:
            return
        try:
            if self.pet.menu.winfo_ismapped():
                return
        except tk.TclError:
            pass
        pointer_x, pointer_y = self.root.winfo_pointerxy()
        if (
            self._inside(pointer_x, pointer_y, self.panel.rect())
            or self._inside(pointer_x, pointer_y, self.pet.rect())
            or self.strategy_popup.contains(pointer_x, pointer_y)
        ):
            return
        self._collapse_panel()

    def _update_hover(self) -> None:
        if self._dashboard_visible() or self.pet.dragging or not self.panel.visible:
            self.strategy_popup.hide()
            self._hover_hide_at = None
            return
        pointer_x, pointer_y = self.root.winfo_pointerxy()
        over_panel = self._inside(pointer_x, pointer_y, self.panel.rect())
        over_popup = self.strategy_popup.contains(pointer_x, pointer_y)
        if over_panel or over_popup:
            self._hover_hide_at = None
            snapshot = self.controller.snapshot
            if over_panel or self.strategy_popup.visible:
                self.strategy_popup.show(snapshot, self.panel.rect())
            return
        if self.strategy_popup.visible:
            now = time.monotonic()
            if self._hover_hide_at is None:
                self._hover_hide_at = now + 0.35
            elif now >= self._hover_hide_at:
                self.strategy_popup.hide()
                self._hover_hide_at = None

    def _process_trade_alerts(self) -> None:
        snapshot = self.controller.snapshot
        if not snapshot.accounts:
            return
        max_position = int(self.config.get("max_position_g", 10))
        max_buys = int(self.config.get("max_buys_per_day", 5))
        max_sells = int(self.config.get("max_sells_per_day", 5))
        for trade in reversed(snapshot.recent_trades):
            key = (trade.strategy_key, trade.ts, trade.side, trade.grams, trade.price)
            if key in self._seen_trades:
                continue
            self._seen_trades.add(key)
            if trade.ts < self._started_at - timedelta(seconds=120):
                continue
            if trade.ts > snapshot.now + timedelta(seconds=90):
                continue
            account = snapshot.account(trade.strategy_key)
            name = account.meta.name if account else trade.strategy_key
            buys_today = (
                sum(1 for item in account.today_ops if item.side == "BUY") if account else 0
            )
            sells_today = (
                sum(1 for item in account.today_ops if item.side == "SELL") if account else 0
            )
            self.trade_toast.enqueue(
                trade,
                name,
                buys_today,
                sells_today,
                max_buys,
                max_sells,
                max_position,
                anchor=self._anchor_rect(),
            )
            log.info(
                "策略成交：%s %s %sg @%.2f，时间 %s",
                name,
                side_label(trade.side),
                trade.grams,
                trade.price,
                trade.ts.strftime("%m-%d %H:%M"),
            )

    def quit(self) -> None:
        log.info("收到退出命令")
        self.controller.stop()
        for widget in (self.trade_toast, self.strategy_popup, self.panel, self.dashboard):
            if widget is None:
                continue
            try:
                if widget is self.dashboard:
                    if widget.winfo_exists():
                        widget.destroy()
                else:
                    widget.close() if hasattr(widget, "close") else widget.destroy()
            except tk.TclError:
                pass
        try:
            self.pet.close()
        except tk.TclError:
            pass

    def _report_callback_exception(self, exc_type, exc_value, exc_tb) -> None:
        log.error("界面回调异常", exc_info=(exc_type, exc_value, exc_tb))
        try:
            if self.dashboard is not None and self.dashboard.winfo_exists():
                self.dashboard.notice_label.configure(
                    text=f"界面异常：{exc_value}", fg=UP
                )
        except Exception:  # noqa: BLE001
            pass

    def run(self) -> None:
        self.root.mainloop()


def main() -> int:
    setup_logging()
    try:
        app = GoldPetApplication()
    except Exception:  # noqa: BLE001
        log.exception("启动失败")
        raise
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
