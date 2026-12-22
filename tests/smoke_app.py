from __future__ import annotations

import shutil
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import ImageGrab  # noqa: E402

from gold_pet.app import GoldPetApplication, setup_logging  # noqa: E402
from gold_pet.models import Trade  # noqa: E402


def crop_widget(full, widget, path: Path) -> None:
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    w, h = widget.winfo_width(), widget.winfo_height()
    full.crop((x, y, x + w, y + h)).save(path)


def main() -> None:
    setup_logging()
    app = GoldPetApplication()
    out_dir = ROOT / "screenshots"
    out_dir.mkdir(exist_ok=True)
    state = {"stage": 0}

    def capture(name: str) -> None:
        full = ImageGrab.grab()
        full.save(out_dir / f"{name}_full.png")
        dash = app.dashboard
        if dash is not None and dash.winfo_exists() and dash.winfo_viewable():
            crop_widget(full, dash, out_dir / f"{name}.png")
        if app.panel.visible:
            crop_widget(full, app.panel.window, out_dir / f"{name}_panel.png")
        crop_widget(full, app.root, out_dir / f"{name}_ball.png")
        if app.strategy_popup.visible:
            crop_widget(full, app.strategy_popup.window, out_dir / f"{name}_popup.png")
        if app.trade_toast._active:
            crop_widget(full, app.trade_toast.window, out_dir / f"{name}_toast.png")

    def next_step() -> None:
        stage = state["stage"]
        snapshot = app.controller.snapshot
        if stage == 0:
            if snapshot.accounts:
                app.open_dashboard()
                if app.dashboard is not None:
                    app.dashboard.attributes("-topmost", True)
                    app.dashboard.lift()
                app.root.update()
                state["stage"] = 1
                app.root.after(1600, next_step)
            else:
                print("waiting", snapshot.loading, snapshot.data_note, snapshot.error)
                app.root.after(800, next_step)
        elif stage == 1:
            if snapshot.loading or snapshot.data_note.startswith("缓存"):
                app.root.after(500, next_step)
                return
            app.dashboard._select_tab("overview")
            app.root.update()
            capture("smoke_overview")
            print("snapshot", snapshot.data_note, snapshot.error, "version", snapshot.version)
            print(
                "intraday",
                snapshot.intraday_seq,
                len(snapshot.intraday_points),
                "can_trade",
                snapshot.can_trade,
                snapshot.status_text,
            )
            for key, card in app.dashboard.cards.items():
                frame = card["frame"]
                body = frame.winfo_children()[1]
                print(
                    "card",
                    key,
                    "frame",
                    frame.winfo_width(),
                    frame.winfo_height(),
                    "body req/h",
                    body.winfo_reqheight(),
                    body.winfo_height(),
                )
            app.dashboard._select_tab("price")
            app.root.update()
            state["stage"] = 2
            app.root.after(1200, next_step)
        elif stage == 2:
            capture("smoke_price")
            app.dashboard._select_tab("chart")
            app.root.update()
            state["stage"] = 3
            app.root.after(1300, next_step)
        elif stage == 3:
            capture("smoke_chart")
            app.dashboard._select_tab("trades")
            app.root.update()
            state["stage"] = 4
            app.root.after(700, next_step)
        elif stage == 4:
            capture("smoke_trades")
            app.dashboard._select_tab("rules")
            app.root.update()
            state["stage"] = 5
            app.root.after(700, next_step)
        elif stage == 5:
            capture("smoke_rules")
            print(
                "windows",
                app.dashboard.winfo_width(),
                app.dashboard.winfo_height(),
                app.root.winfo_x(),
                app.root.winfo_y(),
            )
            app.dashboard.hide()
            app.root.attributes("-topmost", True)
            app.root.lift()
            app.root.update()
            crop_widget(ImageGrab.grab(), app.root, out_dir / "floating_ball.png")
            app.toggle_panel()
            app.root.update()
            state["stage"] = 6
            app.root.after(700, next_step)
        elif stage == 6:
            crop_widget(ImageGrab.grab(), app.panel.window, out_dir / "floating_box.png")
            # 截图工具的鼠标钩子会拦住真实悬停；这里暂时冻结轮询，直接展示策略弹层核对绘制。
            app._update_hover = lambda: None
            app.strategy_popup.show(snapshot, app.panel.rect())
            for _ in range(30):
                app.root.update()
                time.sleep(0.02)
            print("hover_visible", app.strategy_popup.visible)
            capture("smoke_hover")
            state["stage"] = 7
            app.root.after(500, next_step)
        elif stage == 7:
            app.strategy_popup.hide()
            print("hover_hidden", not app.strategy_popup.visible)
            trade = snapshot.recent_trades[0] if snapshot.recent_trades else None
            account = snapshot.account(trade.strategy_key) if trade else None
            if trade is None and snapshot.accounts:
                account = snapshot.accounts[0]
                price = snapshot.quote.price if snapshot.quote else snapshot.start_price
                order_grams = list(app.config.get("order_grams", [1, 2, 3]))
                sample_grams = 2 if 2 in order_grams else int(order_grams[0])
                trade = Trade(
                    trade_id=1,
                    strategy_key=account.meta.key,
                    ts=datetime.now(),
                    trade_day=date.today(),
                    side="BUY",
                    grams=sample_grams,
                    price=price,
                    fee=0.0,
                    cash_after=account.cash,
                    position_after=account.position + sample_grams,
                    avg_cost_before=account.avg_cost,
                    avg_cost_after=price,
                    realized_pnl=0.0,
                    total_return_pct=account.return_pct,
                    reason="截图用示例成交",
                )
            if trade is not None and account is not None:
                buys_today = sum(1 for item in account.today_ops if item.side == "BUY") or 1
                sells_today = sum(1 for item in account.today_ops if item.side == "SELL")
                app.trade_toast.enqueue(
                    trade,
                    account.meta.name,
                    buys_today,
                    sells_today,
                    int(app.config.get("max_buys_per_day", 5)),
                    int(app.config.get("max_sells_per_day", 5)),
                    int(app.config.get("max_position_g", 10)),
                    anchor=app._anchor_rect(),
                )
            state["stage"] = 8
            app.root.after(500, next_step)
        elif stage == 8:
            print("toast_active", app.trade_toast._active)
            capture("smoke_toast")
            for src_name, dst_name in (
                ("smoke_overview.png", "dashboard_overview.png"),
                ("smoke_price.png", "dashboard_price.png"),
                ("smoke_chart.png", "dashboard_equity.png"),
                ("smoke_trades.png", "dashboard_trades.png"),
                ("smoke_rules.png", "dashboard_rules.png"),
                ("smoke_hover_popup.png", "strategy_panel.png"),
                ("smoke_toast_toast.png", "trade_alert.png"),
            ):
                source = out_dir / src_name
                if source.exists():
                    shutil.copyfile(source, out_dir / dst_name)
            state["stage"] = 9
            app.root.after(500, app.quit)

    app.root.after(400, next_step)
    app.root.mainloop()


if __name__ == "__main__":
    main()
