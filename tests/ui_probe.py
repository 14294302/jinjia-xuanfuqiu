from __future__ import annotations

import sys
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import ImageGrab  # noqa: E402

from gold_pet.config import load_config, cache_dir  # noqa: E402
from gold_pet.dashboard import Dashboard  # noqa: E402
from gold_pet.data_source import data_source_from_config  # noqa: E402
from gold_pet.engine import TradingEngine  # noqa: E402
from gold_pet.pet_window import FloatingBall  # noqa: E402
from gold_pet.state import make_snapshot  # noqa: E402


class FakeController:
    def __init__(self, snapshot):
        self.snapshot = snapshot


def main() -> None:
    cfg = load_config()
    ds = data_source_from_config(cfg, cache_dir())
    bars, _ = ds.load_bars_cache()
    daily, _ = ds.load_daily_cache()
    quote, _ = ds.load_quote_cache()
    now = datetime.now()
    engine = TradingEngine(config=cfg, bars=bars, daily=daily, now=now)
    snapshot = make_snapshot(
        engine=engine,
        quote=quote,
        config=cfg,
        now=now,
        loading=False,
        error=None,
        data_note="实时 · 新浪财经/东方财富",
        version=1,
        quote_seq=1,
    )
    controller = FakeController(snapshot)
    root = tk.Tk()
    pet = FloatingBall(
        root,
        controller,
        on_toggle_panel=lambda: None,
        on_open_dashboard=lambda: None,
        on_exit=root.destroy,
    )
    dashboard = Dashboard(root, controller, cfg)
    dashboard.show()
    for _ in range(20):
        root.update()
        time.sleep(0.05)
    root.update()
    print("screen", root.winfo_screenwidth(), root.winfo_screenheight())
    print("pet geometry", root.winfo_x(), root.winfo_y(), root.winfo_width(), root.winfo_height())
    print("dashboard geometry", dashboard.winfo_x(), dashboard.winfo_y(), dashboard.winfo_width(), dashboard.winfo_height())
    for key, card in dashboard.cards.items():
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
    out_dir = ROOT / "screenshots"
    out_dir.mkdir(exist_ok=True)
    time.sleep(0.6)
    root.update()
    # 截全屏后再按窗口位置裁剪；桌宠是透明分层窗口，必须用桌面截图。
    full = ImageGrab.grab()
    full.save(out_dir / "ui_probe_full.png")
    dx, dy = dashboard.winfo_rootx(), dashboard.winfo_rooty()
    dw, dh = dashboard.winfo_width(), dashboard.winfo_height()
    full.crop((dx, dy, dx + dw, dy + dh)).save(out_dir / "ui_probe_dashboard.png")
    px, py, pw, ph = (
        root.winfo_rootx(),
        root.winfo_rooty(),
        root.winfo_width(),
        root.winfo_height(),
    )
    full.crop((px, py, px + pw, py + ph)).save(out_dir / "ui_probe_pet.png")
    print("saved", out_dir)
    for _ in range(5):
        root.update()
        time.sleep(0.05)
    dashboard.destroy()
    root.destroy()


if __name__ == "__main__":
    main()
