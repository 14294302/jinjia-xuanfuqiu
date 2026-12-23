from __future__ import annotations

import tkinter as tk
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import ttk
from typing import Any

import matplotlib
import matplotlib.dates as mdates
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter

from .controller import GoldPetController
from .models import StrategyMeta
from .state import AccountView, AppSnapshot
from .strategies import STRATEGY_METAS
from .ui_theme import (
    BG,
    BG_2,
    BLUE,
    BORDER,
    BORDER_SOFT,
    DANGER_BG,
    DIM,
    DOWN,
    GOLD,
    GOLD_SOFT,
    MUTED,
    NEUTRAL,
    PANEL,
    PANEL_2,
    PANEL_3,
    SUCCESS_BG,
    TEXT,
    TEXT_SOFT,
    UP,
    WARN_BG,
    fmt_clock,
    fmt_datetime,
    fmt_money,
    fmt_pct,
    fmt_price,
    pnl_color,
    side_label,
    tk_font,
)

matplotlib.rcParams["font.sans-serif"] = [
    "SimHei",
    "Microsoft YaHei",
    "Arial Unicode MS",
    "DejaVu Sans",
]
matplotlib.rcParams["axes.unicode_minus"] = False


def _volume_text(value: float) -> str:
    if value >= 10000:
        return f"{value / 10000:.1f}万"
    return f"{value:.0f}"


class Dashboard(tk.Toplevel):
    TABS = (
        ("overview", "大师总览"),
        ("price", "3交易日金价"),
        ("chart", "净值曲线"),
        ("trades", "交易明细"),
        ("rules", "口径与规则"),
    )
    TRADE_COLUMNS = (
        ("time", "时间", 112, "w"),
        ("trade_day", "交易日", 66, "center"),
        ("strategy", "大师", 92, "w"),
        ("side", "方向", 48, "center"),
        ("price", "价格(元/g)", 82, "e"),
        ("grams", "克数", 44, "e"),
        ("fee", "手续费(元)", 74, "e"),
        ("position", "成交后持仓", 78, "center"),
        ("realized", "实现盈亏(元)", 92, "e"),
        ("return", "成交后累计", 82, "e"),
        ("reason", "触发原因", 390, "w"),
    )

    def __init__(self, master: tk.Misc, controller: GoldPetController, config: dict[str, Any]):
        super().__init__(master)
        self.controller = controller
        self.config = config
        self._after_id: str | None = None
        self._tab = "overview"
        self._overview_key: tuple | None = None
        self._price_key: tuple | None = None
        self._chart_key: tuple | None = None
        self._trade_sig: tuple | None = None
        self._rules_key: tuple | None = None
        self._chart_resize_after: str | None = None
        self._chart_size: tuple[float, float] = (10.5, 5.4)
        self._price_resize_after: str | None = None
        self._price_size: tuple[float, float] = (10.5, 5.4)
        self.cards: dict[str, dict[str, Any]] = {}
        self.pages: dict[str, tk.Frame] = {}
        self.tab_buttons: dict[str, dict[str, Any]] = {}
        self.stats_labels: dict[str, tk.Label] = {}
        self.attitude_labels: dict[str, tk.Label] = {}
        self.rule_snapshot_version: int | None = None

        self.title("金宝 · 四级策略台")
        try:
            self.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        self.configure(bg=BG)
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"
        if icon_path.exists():
            try:
                self.iconbitmap(str(icon_path))
            except tk.TclError:
                pass
        self._setup_style()
        self._center_window()
        self._build_topbar()
        self._build_tabs()
        self.content = tk.Frame(self, bg=BG)
        self.content.pack(fill="both", expand=True)
        self._build_overview_page()
        self._build_price_page()
        self._build_chart_page()
        self._build_trades_page()
        self._build_rules_page()
        self._select_tab("overview")
        self.protocol("WM_DELETE_WINDOW", self.hide)
        self._tick()

    # ---------- window ----------
    def _center_window(self) -> None:
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        width = min(1120, screen_w - 120)
        height = min(800, screen_h - 120)
        x = max(20, (screen_w - width) // 2)
        y = max(20, (screen_h - height) // 2 - 18)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.minsize(min(1000, width), min(700, height))

    def hide(self) -> None:
        self.withdraw()
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def show(self) -> None:
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except tk.TclError:
            pass
        if self._after_id is None:
            self._tick()

    # ---------- style ----------
    def _setup_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Gold.Treeview",
            background=PANEL,
            fieldbackground=PANEL,
            foreground=TEXT_SOFT,
            borderwidth=0,
            rowheight=29,
            font=tk_font(8),
        )
        style.configure(
            "Gold.Treeview.Heading",
            background=PANEL_3,
            foreground=MUTED,
            relief="flat",
            borderwidth=0,
            padding=(6, 6),
            font=tk_font(8, "bold"),
        )
        style.map(
            "Gold.Treeview",
            background=[("selected", GOLD_SOFT)],
            foreground=[("selected", TEXT)],
        )
        style.configure(
            "Gold.Vertical.TScrollbar",
            background=PANEL_3,
            troughcolor=PANEL,
            bordercolor=PANEL,
            arrowcolor=MUTED,
            lightcolor=PANEL_3,
            darkcolor=PANEL_3,
        )
        style.configure(
            "Gold.Horizontal.TScrollbar",
            background=PANEL_3,
            troughcolor=PANEL,
            bordercolor=PANEL,
            arrowcolor=MUTED,
            lightcolor=PANEL_3,
            darkcolor=PANEL_3,
        )
        style.configure(
            "Gold.TCombobox",
            fieldbackground=PANEL_3,
            background=PANEL_3,
            foreground=TEXT,
            arrowcolor=MUTED,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=5,
        )
        style.map(
            "Gold.TCombobox",
            fieldbackground=[("readonly", PANEL_3)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", PANEL_3)],
            selectforeground=[("readonly", TEXT)],
        )

    # ---------- top bar ----------
    def _build_topbar(self) -> None:
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=24, pady=(14, 6))
        left = tk.Frame(bar, bg=BG)
        left.pack(side="left", anchor="w")
        title_row = tk.Frame(left, bg=BG)
        title_row.pack(anchor="w")
        tk.Label(title_row, text="金宝", bg=BG, fg=GOLD, font=tk_font(18, "bold")).pack(side="left")
        tk.Label(title_row, text="  黄金日内策略台", bg=BG, fg=TEXT, font=tk_font(14, "bold")).pack(side="left")
        sketch = tk.Canvas(title_row, width=78, height=22, bg=BG, highlightthickness=0)
        sketch.pack(side="left", padx=(10, 0))
        sketch.create_line(
            15, 4, 17, 10, 23, 12, 17, 14, 15, 20, 13, 14, 7, 12, 13, 10, 15, 4,
            fill=GOLD, width=1.1,
        )
        sketch.create_line(
            28, 13, 34, 10, 40, 13, 46, 10, 52, 13, 58, 10, 64, 13, 70, 10,
            fill=BORDER, width=1.1,
        )
        right = tk.Frame(bar, bg=BG)
        right.pack(side="right", anchor="e")
        self.status_chip = tk.Label(
            right,
            text="加载中",
            bg=WARN_BG,
            fg=GOLD,
            font=tk_font(9, "bold"),
            padx=10,
            pady=5,
        )
        self.status_chip.pack(side="left", padx=(0, 10))
        self.data_note_label = tk.Label(
            right, text="正在连接行情…", bg=BG, fg=MUTED, font=tk_font(9)
        )
        self.data_note_label.pack(side="left", padx=(0, 14))
        self.clock_label = tk.Label(
            right, text="--:--:--", bg=BG, fg=TEXT_SOFT, font=tk_font(9, numeric=True)
        )
        self.clock_label.pack(side="left", padx=(0, 14))
        hide_button = tk.Button(
            right,
            text="隐藏面板",
            command=self.hide,
            bg=PANEL_3,
            fg=TEXT_SOFT,
            activebackground=PANEL_3,
            activeforeground=TEXT,
            bd=0,
            highlightthickness=0,
            relief="flat",
            font=tk_font(9),
            padx=12,
            pady=5,
            cursor="hand2",
        )
        hide_button.pack(side="left")

    # ---------- tabs ----------
    def _build_tabs(self) -> None:
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", padx=24, pady=(2, 0))
        for key, label in self.TABS:
            holder = tk.Frame(row, bg=BG)
            holder.pack(side="left", padx=(0, 8))
            button = tk.Button(
                holder,
                text=label,
                command=lambda k=key: self._select_tab(k),
                bg=BG,
                fg=MUTED,
                activebackground=BG,
                activeforeground=TEXT,
                bd=0,
                highlightthickness=0,
                relief="flat",
                font=tk_font(9, "bold"),
                padx=12,
                pady=6,
                cursor="hand2",
            )
            button.pack()
            indicator = tk.Frame(holder, bg=BG, height=2)
            indicator.pack(fill="x")
            self.tab_buttons[key] = {"button": button, "indicator": indicator}

    def _select_tab(self, key: str) -> None:
        if key not in self.pages:
            return
        self._tab = key
        for tab_key, page in self.pages.items():
            if tab_key == key:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        for tab_key, widgets in self.tab_buttons.items():
            active = tab_key == key
            widgets["button"].configure(fg=GOLD if active else MUTED)
            widgets["indicator"].configure(bg=GOLD if active else BG)
        snapshot = self.controller.snapshot
        if key == "overview":
            self._refresh_overview(snapshot, force=True)
        elif key == "price":
            self._refresh_price_chart(snapshot, force=True)
        elif key == "chart":
            self._refresh_chart(snapshot, force=True)
        elif key == "trades":
            self._refresh_trades(snapshot, force=True)
        elif key == "rules":
            self._refresh_rules(snapshot, force=True)

    # ---------- overview page ----------
    def _build_overview_page(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["overview"] = page
        page.grid_columnconfigure(0, weight=1)
        page.grid_columnconfigure(1, weight=0, minsize=235)
        page.grid_rowconfigure(1, weight=1)

        price_card = tk.Frame(
            page, bg=PANEL, highlightbackground=BORDER, highlightthickness=1
        )
        price_card.grid(row=0, column=0, sticky="nsew", padx=(24, 8), pady=(14, 8))
        self._sketch_strip(price_card, GOLD, width=8)
        price_body = tk.Frame(price_card, bg=PANEL)
        price_body.pack(side="left", fill="both", expand=True, padx=(16, 16), pady=(10, 10))
        left = tk.Frame(price_body, bg=PANEL)
        left.pack(side="left", anchor="w")
        symbol = f"{self.config.get('display_name', '沪金主连')} {self.config.get('symbol', 'AU0')}"
        unit = self.config.get("unit", "元/克")
        self.price_symbol_label = tk.Label(
            left, text=f"{symbol} · {unit}", bg=PANEL, fg=MUTED, font=tk_font(9)
        )
        self.price_symbol_label.pack(anchor="w")
        price_row = tk.Frame(left, bg=PANEL)
        price_row.pack(anchor="w", pady=(2, 0))
        self.price_label = tk.Label(
            price_row, text="--", bg=PANEL, fg=TEXT, font=tk_font(26, "bold", numeric=True)
        )
        self.price_label.pack(side="left", anchor="s")
        self.change_label = tk.Label(
            price_row,
            text="—",
            bg=PANEL_3,
            fg=NEUTRAL,
            font=tk_font(11, "bold", numeric=True),
            padx=8,
            pady=3,
        )
        self.change_label.pack(side="left", anchor="s", padx=(10, 0), pady=(0, 6))
        self.price_meta_label = tk.Label(
            left, text="等待实时行情…", bg=PANEL, fg=DIM, font=tk_font(8)
        )
        self.price_meta_label.pack(anchor="w", pady=(0, 0))

        stats = tk.Frame(price_body, bg=PANEL)
        stats.pack(side="right", anchor="e")
        stat_defs = (
            ("prev_settlement", "昨结"),
            ("open", "今开"),
            ("high", "最高"),
            ("low", "最低"),
            ("volume", "成交量"),
            ("open_interest", "持仓量"),
        )
        for index, (key, label) in enumerate(stat_defs):
            box = tk.Frame(stats, bg=PANEL)
            box.grid(row=index // 3, column=index % 3, sticky="e", padx=(14, 0), pady=(2, 3))
            tk.Label(box, text=label, bg=PANEL, fg=DIM, font=tk_font(8)).pack(anchor="e")
            value_label = tk.Label(
                box, text="--", bg=PANEL, fg=TEXT_SOFT, font=tk_font(11, "bold", numeric=True)
            )
            value_label.pack(anchor="e")
            self.stats_labels[key] = value_label

        rail = self._build_attitude_card(page)
        rail.grid(row=0, column=1, sticky="nsew", padx=(0, 24), pady=(14, 8))

        cards_frame = tk.Frame(page, bg=BG)
        cards_frame.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=18, pady=(0, 2))
        for column in range(3):
            cards_frame.grid_columnconfigure(column, weight=1, uniform="cardcol")
        for row_index in range(2):
            cards_frame.grid_rowconfigure(row_index, weight=1, uniform="cardrow")
        for index, meta in enumerate(STRATEGY_METAS):
            card = self._build_strategy_card(cards_frame, meta)
            card.grid(
                row=index // 3,
                column=index % 3,
                sticky="nsew",
                padx=6,
                pady=6,
            )
        info_card = self._build_info_card(cards_frame)
        info_card.grid(row=1, column=2, sticky="nsew", padx=6, pady=6)
        forecast_card = self._build_forecast_card(cards_frame)
        forecast_card.grid(row=1, column=1, sticky="nsew", padx=6, pady=6)

        self.notice_label = tk.Label(
            page,
            text="",
            bg=BG,
            fg=DIM,
            font=tk_font(9),
            anchor="w",
        )
        self.notice_label.grid(row=2, column=0, columnspan=2, sticky="ew", padx=28, pady=(0, 8))

    def _sketch_strip(self, parent: tk.Misc, color: str, width: int = 8) -> tk.Canvas:
        """手绘感竖线：轻微左右摆动的彩色笔触，代替生硬的色块。"""
        canvas = tk.Canvas(
            parent,
            width=width,
            height=8,
            bg=PANEL,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(side="left", fill="y")

        def redraw(_event: tk.Event | None = None) -> None:
            canvas.delete("all")
            height = canvas.winfo_height()
            if height < 6:
                return
            points: list[float] = []
            for index, y in enumerate(range(-4, height + 9, 6)):
                phase = index % 3
                x = width * 0.48 + (0.9 if phase == 0 else -0.7 if phase == 1 else 0.2)
                points.extend((x, y))
            canvas.create_line(
                points,
                fill=color,
                width=2.5,
                smooth=True,
                capstyle="round",
            )

        canvas.bind("<Configure>", redraw)
        return canvas

    def _build_attitude_card(self, parent: tk.Misc) -> tk.Frame:
        card = tk.Frame(
            parent,
            bg=PANEL,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        body = tk.Frame(card, bg=PANEL)
        body.pack(fill="both", expand=True, padx=(14, 14), pady=(10, 8))
        tk.Label(
            body, text="大师态度", bg=PANEL, fg=TEXT, font=tk_font(12, "bold")
        ).pack(anchor="w")
        rows = tk.Frame(body, bg=PANEL)
        rows.pack(fill="both", expand=True, pady=(4, 0))
        for meta in STRATEGY_METAS:
            row = tk.Frame(rows, bg=PANEL)
            row.pack(fill="x", pady=2)
            dot = tk.Frame(row, bg=meta.color, width=3, height=18)
            dot.pack(side="left")
            dot.pack_propagate(False)
            tk.Label(
                row, text=meta.name, bg=PANEL, fg=TEXT, font=tk_font(9)
            ).pack(side="left", padx=(8, 0))
            pill = tk.Label(
                row,
                text="—",
                bg=PANEL_3,
                fg=MUTED,
                font=tk_font(8, "bold"),
                padx=8,
                pady=2,
            )
            pill.pack(side="right")
            self.attitude_labels[meta.key] = pill
        return card

    def _build_strategy_card(self, parent: tk.Misc, meta: StrategyMeta) -> tk.Frame:
        card = tk.Frame(
            parent,
            bg=PANEL,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        self._sketch_strip(card, meta.color, width=8)
        body = tk.Frame(card, bg=PANEL)
        body.pack(side="left", fill="both", expand=True, padx=(10, 10), pady=(8, 7))
        body.grid_columnconfigure(0, weight=1)

        header = tk.Frame(body, bg=PANEL)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(3, weight=1)
        tk.Label(header, text=meta.name, bg=PANEL, fg=TEXT, font=tk_font(13, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        tk.Label(
            header,
            text=meta.school,
            bg=PANEL_3,
            fg=MUTED,
            font=tk_font(8),
            padx=5,
            pady=1,
        ).grid(row=0, column=1, sticky="w", padx=(6, 0))
        today_label = tk.Label(header, text="买-- 卖--", bg=PANEL, fg=MUTED, font=tk_font(8))
        today_label.grid(row=0, column=4, sticky="e")

        return_row = tk.Frame(body, bg=PANEL)
        return_row.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        return_row.grid_columnconfigure(1, weight=1)
        return_box = tk.Frame(return_row, bg=PANEL)
        return_box.grid(row=0, column=0, sticky="sw")
        tk.Label(return_box, text="累计超额", bg=PANEL, fg=DIM, font=tk_font(8)).pack(anchor="w")
        return_label = tk.Label(
            return_box,
            text="--",
            bg=PANEL,
            fg=NEUTRAL,
            font=tk_font(17, "bold", numeric=True),
        )
        return_label.pack(anchor="w")
        pnl_box = tk.Frame(return_row, bg=PANEL)
        pnl_box.grid(row=0, column=1, sticky="e")
        tk.Label(pnl_box, text="累计盈亏", bg=PANEL, fg=DIM, font=tk_font(8)).pack(anchor="e")
        pnl_label = tk.Label(
            pnl_box,
            text="--",
            bg=PANEL,
            fg=NEUTRAL,
            font=tk_font(11, "bold", numeric=True),
        )
        pnl_label.pack(anchor="e")
        raw_return_label = tk.Label(
            pnl_box,
            text="策略 --",
            bg=PANEL,
            fg=NEUTRAL,
            font=tk_font(8, "bold", numeric=True),
        )
        raw_return_label.pack(anchor="e", pady=(2, 0))
        return5_label = tk.Label(
            pnl_box,
            text="5日超额 --",
            bg=PANEL,
            fg=NEUTRAL,
            font=tk_font(8, "bold", numeric=True),
        )
        return5_label.pack(anchor="e", pady=(2, 0))
        today_return_label = tk.Label(
            pnl_box,
            text="今日 --",
            bg=PANEL,
            fg=NEUTRAL,
            font=tk_font(8, "bold", numeric=True),
        )
        today_return_label.pack(anchor="e", pady=(2, 0))

        metrics_label = tk.Label(
            body,
            text="持仓 --/--g · 现金 -- · 均价 --",
            bg=PANEL,
            fg=TEXT_SOFT,
            font=tk_font(8),
            justify="left",
            anchor="w",
            wraplength=310,
        )
        metrics_label.grid(row=2, column=0, sticky="ew", pady=(7, 2))
        ops_header = tk.Frame(body, bg=PANEL)
        ops_header.grid(row=3, column=0, sticky="ew", pady=(5, 0))
        ops_header.grid_columnconfigure(0, weight=1)
        tk.Label(ops_header, text="今日操作", bg=PANEL, fg=MUTED, font=tk_font(8)).grid(
            row=0, column=0, sticky="w"
        )
        leader_badge = tk.Label(
            ops_header,
            text="5日超额第一",
            bg=GOLD_SOFT,
            fg=GOLD,
            font=tk_font(8, "bold"),
            padx=5,
            pady=1,
        )
        leader_badge.grid(row=0, column=1, sticky="e")
        leader_badge.grid_remove()
        ops_text = tk.Text(
            body,
            height=2,
            width=1,
            wrap="word",
            bg=PANEL,
            fg=TEXT_SOFT,
            bd=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            font=tk_font(8),
            spacing1=1,
            spacing3=1,
            cursor="arrow",
            takefocus=0,
            exportselection=False,
        )
        ops_text.tag_configure("buy", foreground=UP)
        ops_text.tag_configure("sell", foreground=DOWN)
        ops_text.tag_configure("sep", foreground=DIM)
        ops_text.tag_configure("empty", foreground=DIM)
        ops_text.grid(row=4, column=0, sticky="ew", pady=(2, 0))
        ops_text.insert("1.0", "今日暂无操作", "empty")
        ops_text.configure(state="disabled")

        self.cards[meta.key] = {
            "frame": card,
            "leader": leader_badge,
            "today": today_label,
            "return": return_label,
            "pnl": pnl_label,
            "raw_return": raw_return_label,
            "return5": return5_label,
            "today_return": today_return_label,
            "metrics": metrics_label,
            "ops": ops_text,
        }
        wraplabels = (metrics_label,)
        card.bind(
            "<Configure>",
            lambda event, labels=wraplabels: self._update_wraplength(event.width, labels),
        )
        return card

    def _build_info_card(self, parent: tk.Misc) -> tk.Frame:
        card = tk.Frame(
            parent,
            bg=PANEL,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        self._sketch_strip(card, GOLD, width=8)
        body = tk.Frame(card, bg=PANEL)
        body.pack(side="left", fill="both", expand=True, padx=(10, 10), pady=(8, 7))
        body.grid_columnconfigure(0, weight=1)

        header = tk.Frame(body, bg=PANEL)
        header.grid(row=0, column=0, sticky="ew")
        tk.Label(header, text="基准对照", bg=PANEL, fg=TEXT, font=tk_font(13, "bold")).pack(
            side="left"
        )
        self.bench_tag_label = tk.Label(
            header,
            text="买入并持有 --g",
            bg=PANEL_3,
            fg=MUTED,
            font=tk_font(8),
            padx=5,
            pady=1,
        )
        self.bench_tag_label.pack(side="left", padx=(6, 0))

        return_row = tk.Frame(body, bg=PANEL)
        return_row.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        return_row.grid_columnconfigure(1, weight=1)
        self.bench_return_label = tk.Label(
            return_row,
            text="--",
            bg=PANEL,
            fg=NEUTRAL,
            font=tk_font(17, "bold", numeric=True),
        )
        self.bench_return_label.grid(row=0, column=0, sticky="sw")
        pnl_box = tk.Frame(return_row, bg=PANEL)
        pnl_box.grid(row=0, column=1, sticky="e")
        tk.Label(pnl_box, text="累计盈亏", bg=PANEL, fg=DIM, font=tk_font(8)).pack(anchor="e")
        self.bench_pnl_label = tk.Label(
            pnl_box,
            text="--",
            bg=PANEL,
            fg=NEUTRAL,
            font=tk_font(11, "bold", numeric=True),
        )
        self.bench_pnl_label.pack(anchor="e")

        self.bench_start_label = tk.Label(
            body,
            text="记忆起点 -- · 初始权益 --",
            bg=PANEL,
            fg=TEXT_SOFT,
            font=tk_font(8),
            justify="left",
            anchor="w",
            wraplength=310,
        )
        self.bench_start_label.grid(row=2, column=0, sticky="ew", pady=(7, 2))
        return card

    def _build_forecast_card(self, parent: tk.Misc) -> tk.Frame:
        card = tk.Frame(
            parent,
            bg=PANEL,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        self._sketch_strip(card, "#7B86C9", width=8)
        body = tk.Frame(card, bg=PANEL)
        body.pack(side="left", fill="both", expand=True, padx=(10, 10), pady=(8, 7))
        body.grid_columnconfigure(0, weight=1)
        header = tk.Frame(body, bg=PANEL)
        header.grid(row=0, column=0, sticky="ew")
        tk.Label(header, text="神经网络预测", bg=PANEL, fg=TEXT, font=tk_font(13, "bold")).pack(
            side="left"
        )
        tk.Label(
            header,
            text="日线 MLP",
            bg=PANEL_3,
            fg=MUTED,
            font=tk_font(8),
            padx=5,
            pady=1,
        ).pack(side="left", padx=(6, 0))
        self.forecast_label = tk.Label(
            body,
            text="--",
            bg=PANEL,
            fg=NEUTRAL,
            font=tk_font(17, "bold", numeric=True),
        )
        self.forecast_label.grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.forecast_state_label = tk.Label(
            body,
            text="模型加载中",
            bg=PANEL,
            fg=MUTED,
            font=tk_font(9, "bold"),
        )
        self.forecast_state_label.grid(row=2, column=0, sticky="w", pady=(0, 4))
        self.forecast_note_label = tk.Label(
            body,
            text="当日开盘→收盘收益率预测 · 19 特征",
            bg=PANEL,
            fg=TEXT_SOFT,
            font=tk_font(8),
            justify="left",
            anchor="w",
            wraplength=280,
        )
        self.forecast_note_label.grid(row=3, column=0, sticky="ew")
        return card

    def _update_wraplength(self, width: int, labels: tuple[tk.Label, ...]) -> None:
        wrap = max(150, width - 44)
        for label in labels:
            label.configure(wraplength=wrap)

    # ---------- chart page ----------
    def _build_chart_page(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["chart"] = page
        header = tk.Frame(page, bg=BG)
        header.pack(fill="x", padx=24, pady=(14, 4))
        left = tk.Frame(header, bg=BG)
        left.pack(side="left", anchor="w")
        self.chart_title_label = tk.Label(
            left, text="累计超额收益", bg=BG, fg=TEXT, font=tk_font(13, "bold")
        )
        self.chart_title_label.pack(anchor="w")
        tk.Label(
            left,
            text="相对买入持有；关闭勾选可查看原始收益率",
            bg=BG,
            fg=MUTED,
            font=tk_font(9),
        ).pack(anchor="w", pady=(2, 0))
        self.chart_mode_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            header,
            text="相对基准（超额）",
            variable=self.chart_mode_var,
            command=self._on_chart_mode_toggle,
            bg=BG,
            fg=TEXT_SOFT,
            activebackground=BG,
            activeforeground=TEXT,
            selectcolor=PANEL,
            highlightthickness=0,
            font=tk_font(9),
        ).pack(side="right", anchor="e")
        self.chart_container = tk.Frame(page, bg=BG)
        self.chart_container.pack(fill="both", expand=True, padx=18, pady=(4, 12))
        self.figure = Figure(figsize=(10.5, 5.4), dpi=100, facecolor=BG)
        self.chart_canvas = FigureCanvasTkAgg(self.figure, master=self.chart_container)
        widget = self.chart_canvas.get_tk_widget()
        widget.configure(bg=BG, highlightthickness=0)
        widget.pack(fill="both", expand=True)
        self.chart_container.bind("<Configure>", self._on_chart_container_configure)

    def _on_chart_container_configure(self, event: tk.Event) -> None:
        if event.width < 120 or event.height < 120 or self._tab != "chart":
            return
        self._chart_size = (max(6.0, event.width / 100.0), max(3.5, event.height / 100.0))
        if self._chart_resize_after is not None:
            try:
                self.after_cancel(self._chart_resize_after)
            except tk.TclError:
                pass
        self._chart_resize_after = self.after(240, self._redraw_chart_after_resize)

    def _redraw_chart_after_resize(self) -> None:
        self._chart_resize_after = None
        if self._tab == "chart":
            self._refresh_chart(self.controller.snapshot, force=True)

    def _on_chart_mode_toggle(self) -> None:
        self.chart_title_label.configure(
            text="累计超额收益" if self.chart_mode_var.get() else "累计收益率"
        )
        if self._tab == "chart":
            self._refresh_chart(self.controller.snapshot, force=True)

    # ---------- today's gold price page ----------
    def _build_price_page(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["price"] = page
        header = tk.Frame(page, bg=BG)
        header.pack(fill="x", padx=24, pady=(14, 4))
        left = tk.Frame(header, bg=BG)
        left.pack(side="left", anchor="w")
        tk.Label(
            left, text="3交易日金价", bg=BG, fg=TEXT, font=tk_font(13, "bold")
        ).pack(anchor="w")
        tk.Label(
            left,
            text="3个交易日连续拼接 · 今日10秒 · 历史5分钟 · 不含周末",
            bg=BG,
            fg=MUTED,
            font=tk_font(9),
        ).pack(anchor="w", pady=(2, 0))
        self.price_summary_label = tk.Label(
            header, text="等待采样", bg=BG, fg=GOLD, font=tk_font(9, "bold")
        )
        self.price_summary_label.pack(side="right", anchor="e")
        self.price_note_label = tk.Label(
            page,
            text="正在准备3个交易日金价记录…",
            bg=BG,
            fg=DIM,
            font=tk_font(9),
            anchor="w",
        )
        self.price_note_label.pack(side="bottom", fill="x", padx=24, pady=(0, 8))
        self.price_container = tk.Frame(page, bg=BG)
        self.price_container.pack(fill="both", expand=True, padx=18, pady=(4, 4))
        self.price_figure = Figure(figsize=(10.5, 5.4), dpi=100, facecolor=BG)
        self.price_canvas = FigureCanvasTkAgg(self.price_figure, master=self.price_container)
        widget = self.price_canvas.get_tk_widget()
        widget.configure(bg=BG, highlightthickness=0)
        widget.pack(fill="both", expand=True)
        self.price_container.bind("<Configure>", self._on_price_container_configure)

    def _on_price_container_configure(self, event: tk.Event) -> None:
        if event.width < 120 or event.height < 120 or self._tab != "price":
            return
        self._price_size = (max(6.0, event.width / 100.0), max(3.5, event.height / 100.0))
        if self._price_resize_after is not None:
            try:
                self.after_cancel(self._price_resize_after)
            except tk.TclError:
                pass
        self._price_resize_after = self.after(240, self._redraw_price_after_resize)

    def _redraw_price_after_resize(self) -> None:
        self._price_resize_after = None
        if self._tab == "price":
            self._refresh_price_chart(self.controller.snapshot, force=True)

    # ---------- trades page ----------
    def _build_trades_page(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["trades"] = page
        top = tk.Frame(page, bg=BG)
        top.pack(fill="x", padx=24, pady=(14, 4))
        left = tk.Frame(top, bg=BG)
        left.pack(side="left", anchor="w")
        tk.Label(left, text="交易明细", bg=BG, fg=TEXT, font=tk_font(13, "bold")).pack(anchor="w")
        tk.Label(
            left,
            text="四位席位模拟成交 · 按时间倒序",
            bg=BG,
            fg=MUTED,
            font=tk_font(9),
        ).pack(anchor="w", pady=(2, 0))
        right = tk.Frame(top, bg=BG)
        right.pack(side="right", anchor="e")
        tk.Label(right, text="大师筛选", bg=BG, fg=MUTED, font=tk_font(9)).pack(
            side="left", padx=(0, 8)
        )
        self.trade_filter = tk.StringVar(value="全部大师")
        self.trade_filter_box = ttk.Combobox(
            right,
            textvariable=self.trade_filter,
            values=["全部大师", *[meta.name for meta in STRATEGY_METAS]],
            state="readonly",
            style="Gold.TCombobox",
            width=13,
            font=tk_font(9),
        )
        self.trade_filter_box.pack(side="left")
        self.trade_filter_box.bind("<<ComboboxSelected>>", lambda _event: self._refresh_trades(self.controller.snapshot, force=True))
        self.trade_summary_label = tk.Label(
            page, text="等待历史行情…", bg=BG, fg=TEXT_SOFT, font=tk_font(9), anchor="w"
        )
        self.trade_summary_label.pack(fill="x", padx=24, pady=(0, 8))

        table_wrap = tk.Frame(
            page, bg=PANEL, highlightbackground=BORDER, highlightthickness=1
        )
        table_wrap.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        table_wrap.grid_rowconfigure(0, weight=1)
        table_wrap.grid_columnconfigure(0, weight=1)
        columns = [column[0] for column in self.TRADE_COLUMNS]
        self.trade_tree = ttk.Treeview(
            table_wrap,
            columns=columns,
            show="headings",
            style="Gold.Treeview",
            selectmode="browse",
        )
        for key, title, width, anchor in self.TRADE_COLUMNS:
            self.trade_tree.heading(key, text=title, anchor="w" if anchor == "w" else "center")
            self.trade_tree.column(
                key,
                width=width,
                minwidth=max(40, width // 2),
                anchor=anchor,
                stretch=(key == "reason"),
            )
        self.trade_tree.tag_configure("buy", foreground=UP)
        self.trade_tree.tag_configure("sell", foreground=DOWN)
        vertical = ttk.Scrollbar(
            table_wrap,
            orient="vertical",
            command=self.trade_tree.yview,
            style="Gold.Vertical.TScrollbar",
        )
        horizontal = ttk.Scrollbar(
            table_wrap,
            orient="horizontal",
            command=self.trade_tree.xview,
            style="Gold.Horizontal.TScrollbar",
        )
        self.trade_tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.trade_tree.grid(row=0, column=0, sticky="nsew", padx=(1, 0), pady=(1, 0))
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.trade_tree.bind("<MouseWheel>", self._on_trade_mousewheel)

    def _on_trade_mousewheel(self, event: tk.Event) -> None:
        delta = -1 if event.delta > 0 else 1
        self.trade_tree.yview_scroll(delta * 3, "units")

    # ---------- rules page ----------
    def _build_rules_page(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["rules"] = page
        header = tk.Frame(page, bg=BG)
        header.pack(fill="x", padx=24, pady=(14, 6))
        tk.Label(header, text="口径与规则", bg=BG, fg=TEXT, font=tk_font(13, "bold")).pack(anchor="w")
        wrap = tk.Frame(page, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        wrap.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        wrap.grid_rowconfigure(0, weight=1)
        wrap.grid_columnconfigure(0, weight=1)
        self.rules_text = tk.Text(
            wrap,
            wrap="word",
            bg=PANEL,
            fg=TEXT_SOFT,
            insertbackground=TEXT,
            bd=0,
            highlightthickness=0,
            padx=20,
            pady=14,
            font=tk_font(9),
            spacing1=2,
            spacing3=2,
            selectbackground=GOLD_SOFT,
            selectforeground=TEXT,
        )
        scroll = ttk.Scrollbar(
            wrap,
            orient="vertical",
            command=self.rules_text.yview,
            style="Gold.Vertical.TScrollbar",
        )
        self.rules_text.configure(yscrollcommand=scroll.set)
        self.rules_text.grid(row=0, column=0, sticky="nsew", padx=(1, 0), pady=1)
        scroll.grid(row=0, column=1, sticky="ns")
        self.rules_text.tag_configure("h", font=tk_font(10, "bold"), foreground=GOLD)
        self.rules_text.tag_configure("sub", font=tk_font(9, "bold"), foreground=TEXT)
        self.rules_text.tag_configure("body", font=tk_font(9), foreground=TEXT_SOFT)
        self.rules_text.tag_configure("warn", font=tk_font(9, "bold"), foreground=UP)

    # ---------- refresh loop ----------
    def _tick(self) -> None:
        self._after_id = None
        if not self.winfo_exists() or self.state() == "withdrawn":
            return
        snapshot = self.controller.snapshot
        self._refresh_header(snapshot)
        if self._tab == "overview":
            self._refresh_overview(snapshot)
        elif self._tab == "price":
            self._refresh_price_chart(snapshot)
        elif self._tab == "chart":
            self._refresh_chart(snapshot)
        elif self._tab == "trades":
            self._refresh_trades(snapshot)
        elif self._tab == "rules":
            self._refresh_rules(snapshot)
        try:
            self._after_id = self.after(300, self._tick)
        except tk.TclError:
            self._after_id = None

    def _refresh_header(self, snapshot: AppSnapshot) -> None:
        chip_text, chip_bg, chip_fg = self._chip(snapshot)
        self.status_chip.configure(text=chip_text, bg=chip_bg, fg=chip_fg)
        note = snapshot.data_note
        if len(note) > 36:
            note = note[:35] + "…"
        self.data_note_label.configure(text=note)
        self.clock_label.configure(text=snapshot.now.strftime("%Y-%m-%d %H:%M:%S"))

    def _chip(self, snapshot: AppSnapshot) -> tuple[str, str, str]:
        if snapshot.loading:
            return "加载中", WARN_BG, GOLD
        if not snapshot.accounts:
            return "离线", DANGER_BG, UP
        if snapshot.error:
            return "行情延迟", DANGER_BG, UP
        if snapshot.data_note.startswith("缓存"):
            return "缓存数据", WARN_BG, GOLD
        if snapshot.can_trade:
            return snapshot.status_text, SUCCESS_BG, DOWN
        if snapshot.market_live:
            return snapshot.status_text, WARN_BG, GOLD
        return snapshot.status_text or "休市", PANEL_3, MUTED

    def _refresh_overview(self, snapshot: AppSnapshot, *, force: bool = False) -> None:
        account_bits = tuple(
            (
                account.meta.key,
                round(account.return_pct, 5),
                round(account.excess_return_pct, 5),
                round(account.return_5d_pct, 5),
                round(account.return_5d_excess_pct, 5),
                account.attitude,
                tuple(trade.trade_id for trade in account.today_ops),
            )
            for account in snapshot.accounts
        )
        key = (
            snapshot.version,
            snapshot.quote_seq,
            snapshot.loading,
            snapshot.error,
            snapshot.status_text,
            snapshot.data_note,
            snapshot.leader_5d_key,
            snapshot.leader_5d_return_pct,
            snapshot.benchmark_return_pct,
            snapshot.benchmark_5d_return_pct,
            snapshot.neural_prediction_pct,
            snapshot.neural_prediction_day,
            snapshot.current_trade_day,
            account_bits,
        )
        if not force and key == self._overview_key:
            return
        self._overview_key = key
        self._refresh_price_card(snapshot)
        self._refresh_cards(snapshot)
        self._refresh_info_card(snapshot)
        self._refresh_forecast_card(snapshot)
        self._refresh_attitude_rail(snapshot)
        if snapshot.error:
            self.notice_label.configure(
                text=f"数据延迟：{self._short(snapshot.error, 80)}", fg=UP
            )
            self.notice_label.grid()
        elif snapshot.loading:
            self.notice_label.configure(text="行情加载中…", fg=GOLD)
            self.notice_label.grid()
        else:
            self.notice_label.configure(text="")
            self.notice_label.grid_remove()

    def _refresh_price_card(self, snapshot: AppSnapshot) -> None:
        quote = snapshot.quote
        unit = snapshot.config.get("unit", "元/克")
        if quote is None:
            self.price_symbol_label.configure(
                text=f"{snapshot.config.get('display_name', '沪金主连')} · {unit}"
            )
            self.price_label.configure(text="--", fg=TEXT)
            self.change_label.configure(text="—", bg=PANEL_3, fg=NEUTRAL)
            self.price_meta_label.configure(text="等待实时行情…")
            for label in self.stats_labels.values():
                label.configure(text="--")
            return
        self.price_symbol_label.configure(text=f"{quote.name} · {unit}")
        color = pnl_color(quote.change_pct)
        self.price_label.configure(text=fmt_price(quote.price), fg=TEXT)
        self.change_label.configure(
            text=fmt_pct(quote.change_pct),
            bg={"UP": DANGER_BG, "DOWN": SUCCESS_BG}.get(
                "UP" if quote.change_pct > 0 else "DOWN" if quote.change_pct < 0 else "FLAT",
                PANEL_3,
            ),
            fg=color,
        )
        source = {
            "sina": "新浪财经",
            "sina_xau_cny": "24h · 新浪财经",
            "jd_zheshang": "24h · 京东金融",
            "eastmoney": "东方财富",
        }.get(quote.source, quote.source)
        meta = (
            f"较昨结 {quote.change:+.2f} · 行情 {fmt_clock(quote.quote_time)} · {source}"
        )
        if snapshot.data_note.startswith("缓存"):
            meta = f"缓存行情 · 行情时间 {fmt_clock(quote.quote_time)}"
        self.price_meta_label.configure(text=meta)
        spot = quote.source in ("sina_xau_cny", "jd_zheshang")
        values = {
            "prev_settlement": fmt_price(quote.prev_settlement) if quote.prev_settlement else "--",
            "open": fmt_price(quote.open),
            "high": fmt_price(quote.high),
            "low": fmt_price(quote.low),
            "volume": "--" if spot else _volume_text(quote.volume),
            "open_interest": "--" if spot else _volume_text(quote.open_interest),
        }
        for key, label in self.stats_labels.items():
            label.configure(text=values.get(key, "--"))

    def _refresh_cards(self, snapshot: AppSnapshot) -> None:
        max_buys = int(snapshot.config.get("max_buys_per_day", 5))
        max_sells = int(snapshot.config.get("max_sells_per_day", 5))
        max_position = int(snapshot.config.get("max_position_g", 10))
        for meta in STRATEGY_METAS:
            card = self.cards[meta.key]
            account = snapshot.account(meta.key)
            if account is None:
                card["return"].configure(text="--", fg=NEUTRAL)
                card["pnl"].configure(text="--", fg=NEUTRAL)
                card["raw_return"].configure(text="策略 --", fg=NEUTRAL)
                card["return5"].configure(text="5日超额 --", fg=NEUTRAL)
                card["today_return"].configure(text="今日 --", fg=NEUTRAL)
                card["today"].configure(text="买-- 卖--")
                card["metrics"].configure(text="持仓 --/--g · 现金 -- · 均价 --")
                card["ops"].configure(state="normal")
                card["ops"].delete("1.0", "end")
                card["ops"].insert("1.0", "等待数据", "empty")
                card["ops"].configure(state="disabled")
                card["leader"].grid_remove()
                card["frame"].configure(highlightbackground=BORDER)
                continue
            raw_color = pnl_color(account.return_pct)
            card["return"].configure(
                text=fmt_pct(account.excess_return_pct),
                fg=pnl_color(account.excess_return_pct),
            )
            card["pnl"].configure(
                text=fmt_money(account.profit_cny, signed=True), fg=raw_color
            )
            card["raw_return"].configure(
                text=f"策略 {fmt_pct(account.return_pct)}", fg=raw_color
            )
            card["return5"].configure(
                text=f"5日超额 {fmt_pct(account.return_5d_excess_pct)}",
                fg=pnl_color(account.return_5d_excess_pct),
            )
            card["today_return"].configure(
                text=f"今日 {fmt_pct(account.today_return_pct)}",
                fg=pnl_color(account.today_return_pct),
            )
            buys_today = sum(1 for trade in account.today_ops if trade.side == "BUY")
            sells_today = sum(1 for trade in account.today_ops if trade.side == "SELL")
            card["today"].configure(
                text=f"买{buys_today}/{max_buys} 卖{sells_today}/{max_sells}"
            )
            avg_cost = fmt_price(account.avg_cost) if account.position > 0 else "—"
            card["metrics"].configure(
                text=(
                    f"持仓 {account.position}/{max_position}g · 现金 {fmt_money(account.cash)}"
                    f" · 均价 {avg_cost}"
                )
            )
            ops_widget = card["ops"]
            ops_widget.configure(state="normal")
            ops_widget.delete("1.0", "end")
            if account.today_ops:
                for index, trade in enumerate(account.today_ops):
                    side = "买" if trade.side == "BUY" else "卖"
                    ops_widget.insert(
                        "end",
                        f"{trade.ts.strftime('%H:%M')} {side} {trade.grams}g @{trade.price:.2f}",
                        "buy" if trade.side == "BUY" else "sell",
                    )
                    if index < len(account.today_ops) - 1:
                        ops_widget.insert("end", "   ", "sep")
            else:
                ops_widget.insert("end", "今日暂无操作", "empty")
            ops_widget.configure(state="disabled")
            is_leader = snapshot.leader_5d_key == meta.key
            card["frame"].configure(highlightbackground=GOLD if is_leader else BORDER)
            if is_leader:
                card["leader"].grid()
            else:
                card["leader"].grid_remove()

    def _refresh_attitude_rail(self, snapshot: AppSnapshot) -> None:
        palette = {
            "up": (DANGER_BG, UP),
            "down": (SUCCESS_BG, DOWN),
            "flat": (PANEL_3, MUTED),
        }
        for meta in STRATEGY_METAS:
            label = self.attitude_labels.get(meta.key)
            if label is None:
                continue
            account = snapshot.account(meta.key)
            if account is None:
                label.configure(text="—", bg=PANEL_3, fg=MUTED)
                continue
            bg, fg = palette.get(account.attitude_tone, (PANEL_3, MUTED))
            label.configure(text=account.attitude, bg=bg, fg=fg)

    def _refresh_info_card(self, snapshot: AppSnapshot) -> None:
        initial_cash = float(snapshot.config.get("initial_cash_g", 10))
        self.bench_tag_label.configure(text=f"买入并持有 {initial_cash:g}g")
        if not snapshot.accounts:
            self.bench_return_label.configure(text="--", fg=NEUTRAL)
            self.bench_pnl_label.configure(text="--", fg=NEUTRAL)
            self.bench_start_label.configure(text="记忆起点 -- · 初始权益 --")
            return
        price = self._valuation_price(snapshot)
        color = pnl_color(snapshot.benchmark_return_pct)
        self.bench_return_label.configure(text=fmt_pct(snapshot.benchmark_return_pct), fg=color)
        bench_pnl = (
            (price - snapshot.start_price) * initial_cash if price is not None else None
        )
        self.bench_pnl_label.configure(text=fmt_money(bench_pnl, signed=True), fg=color)
        self.bench_start_label.configure(
            text=(
                f"记忆自 {snapshot.start_ts:%m-%d} · 起点 "
                f"{fmt_price(snapshot.start_price)}\n"
                f"初始权益 {fmt_money(snapshot.initial_capital)}"
                f" · 5日基准 {fmt_pct(snapshot.benchmark_5d_return_pct)}"
            )
        )

    def _refresh_forecast_card(self, snapshot: AppSnapshot) -> None:
        prediction = snapshot.neural_prediction_pct
        if prediction is None:
            self.forecast_label.configure(text="--", fg=NEUTRAL)
            self.forecast_state_label.configure(text="模型未加载", fg=MUTED)
            self.forecast_note_label.configure(
                text="日线 MLP · 19 特征 → 32/16 → 1 输出"
            )
            return
        color = pnl_color(prediction)
        self.forecast_label.configure(text=fmt_pct(prediction), fg=color)
        day = (
            snapshot.neural_prediction_day.strftime("%m-%d")
            if snapshot.neural_prediction_day
            else "--"
        )
        threshold = snapshot.neural_threshold_pct
        state = "达到做多阈值" if prediction >= threshold else "低于阈值 · 空仓"
        self.forecast_state_label.configure(
            text=f"{day} 开盘→收盘 · {state}",
            fg=pnl_color(prediction) if prediction >= threshold else MUTED,
        )
        self.forecast_note_label.configure(
            text=(
                f"训练截至 {snapshot.neural_model_train_end or '未知'}"
                f" · 阈值 {threshold:.2f}%\n高置信才做多，17:20 清仓"
            )
        )

    # ---------- today's gold price ----------
    def _refresh_price_chart(self, snapshot: AppSnapshot, *, force: bool = False) -> None:
        key = (
            snapshot.intraday_seq,
            snapshot.quote_seq,
            snapshot.loading,
            snapshot.error,
            snapshot.status_text,
            snapshot.now.date(),
            snapshot.price_trading_days,
            len(snapshot.price_points_72h),
            snapshot.price_points_72h[-1].ts if snapshot.price_points_72h else None,
            self._price_size,
            self._tab,
        )
        if not force and key == self._price_key:
            return
        self._price_key = key
        self._draw_price_chart(snapshot)

    def _draw_price_chart(self, snapshot: AppSnapshot) -> None:
        figure = self.price_figure
        figure.clear()
        figure.set_facecolor(BG)
        figure.set_size_inches(self._price_size[0], self._price_size[1], forward=False)
        ax = figure.add_subplot(111)
        ax.set_facecolor(PANEL)
        ax.tick_params(colors=MUTED, labelsize=10.5)
        for spine in ax.spines.values():
            spine.set_color(BORDER)
        ax.grid(
            True, axis="y", color=BORDER_SOFT, linewidth=0.6, alpha=0.85,
            linestyle=(0, (3, 3)),
        )
        points = sorted(snapshot.price_points_72h, key=lambda point: point.ts)
        trading_days = list(snapshot.price_trading_days)
        if not trading_days:
            trading_days = sorted({point.ts.date() for point in points})
        day_index = {day: index for index, day in enumerate(trading_days)}
        x_values: list[float] = []
        y_values: list[float] = []
        previous_ts: datetime | None = None
        for point in points:
            index = day_index.get(point.ts.date())
            if index is None:
                continue
            if previous_ts is not None and point.ts - previous_ts > timedelta(hours=2):
                x_values.append(
                    index * 24.0
                    + point.ts.hour
                    + point.ts.minute / 60.0
                    + point.ts.second / 3600.0
                )
                y_values.append(float("nan"))
            x_values.append(
                index * 24.0
                + point.ts.hour
                + point.ts.minute / 60.0
                + point.ts.second / 3600.0
            )
            y_values.append(point.price)
            previous_ts = point.ts
        prices_all = [value for value in y_values if value == value]
        quote = snapshot.quote
        prev = quote.prev_settlement if quote and quote.prev_settlement > 0 else None
        values = list(prices_all) + ([prev] if prev else [])
        if values:
            low, high = min(values), max(values)
            if high - low < 0.20:
                mid = (high + low) / 2
                low, high = mid - 0.10, mid + 0.10
            pad = (high - low) * 0.15
            ax.set_ylim(low - pad, high + pad)
        ax.set_xlim(0, 72)
        ticks = list(range(0, 73, 6))
        labels: list[str] = []
        for tick in ticks:
            if tick == 72:
                labels.append("")
                continue
            day_part = tick // 24
            hour_part = tick % 24
            if hour_part == 0 and day_part < len(trading_days):
                labels.append(f"{trading_days[day_part]:%m-%d}")
            else:
                labels.append(f"{hour_part:02d}:00")
        ax.set_xticks(ticks)
        ax.set_xticklabels(labels)
        ax.set_xlabel("3个交易日连续 · 每个交易日 00:00–24:00 拼接（不含周末）", color=MUTED, fontsize=11)
        ax.set_ylabel("元/克", color=MUTED, fontsize=11)
        for boundary in (24.0, 48.0):
            ax.axvline(boundary, color=BORDER, linewidth=1.0, linestyle=(0, (3, 3)), zorder=1)
        if x_values:
            low_for_fill = ax.get_ylim()[0]
            ax.fill_between(x_values, y_values, low_for_fill, color=GOLD, alpha=0.08)
            ax.plot(
                x_values,
                y_values,
                color=GOLD,
                linewidth=1.6,
                label="3交易日金价",
                solid_capstyle="round",
            )
            ax.scatter([x_values[-1]], [y_values[-1]], color=GOLD, s=24, zorder=5)
        else:
            ax.text(
                0.5,
                0.55,
                "正在加载3个交易日金价…" if snapshot.loading else "暂无3个交易日金价采样",
                transform=ax.transAxes,
                color=MUTED,
                ha="center",
                va="center",
                fontsize=14,
            )
        if prev is not None:
            ax.axhline(
                prev,
                color="#B38F4A",
                linewidth=1.0,
                linestyle=(0, (4, 3)),
                label=f"昨结 {prev:.2f}",
            )
        if points or prev is not None:
            legend = ax.legend(
                loc="upper left",
                facecolor=PANEL_2,
                edgecolor=BORDER,
                labelcolor=TEXT,
                fontsize=10,
                framealpha=0.95,
            )
            for text in legend.get_texts():
                text.set_color(TEXT)

        if points:
            last_point = points[-1]
            self.price_summary_label.configure(
                text=(
                    f"近3个交易日 · {len(points)} 点 · 高 {max(prices_all):.2f} · "
                    f"低 {min(prices_all):.2f}"
                )
            )
            self.price_note_label.configure(
                text=(
                    f"3个交易日连续拼接 · 今日10秒 + 前两日5分钟K线 · 最近记录 "
                    f"{last_point.ts.strftime('%m-%d %H:%M:%S')} · 文件：data/intraday/"
                    f"{snapshot.config.get('symbol', 'AU0')}_{snapshot.now.date().isoformat()}.csv"
                )
            )
        else:
            self.price_summary_label.configure(text="等待3个交易日金价")
            self.price_note_label.configure(
                text=(
                    f"3个交易日 · 今日每10秒采样，前两日用5分钟K线补齐 · 文件：data/intraday/"
                    f"{snapshot.config.get('symbol', 'AU0')}_{snapshot.now.date().isoformat()}.csv"
                )
            )
        try:
            figure.tight_layout(pad=0.7)
        except Exception:  # noqa: BLE001
            pass
        self.price_canvas.draw_idle()

    # ---------- chart ----------
    def _refresh_chart(self, snapshot: AppSnapshot, *, force: bool = False) -> None:
        key = (
            snapshot.version,
            self._chart_size,
            self._tab,
            self.chart_mode_var.get(),
        )
        if not force and key == self._chart_key:
            return
        self._chart_key = key
        self._draw_chart(snapshot)

    def _draw_chart(self, snapshot: AppSnapshot) -> None:
        self.figure.clear()
        self.figure.set_facecolor(BG)
        self.figure.set_size_inches(self._chart_size[0], self._chart_size[1], forward=False)
        if not snapshot.accounts:
            self.figure.text(
                0.5,
                0.5,
                "等待历史行情加载…" if snapshot.loading else "暂无历史数据",
                color=MUTED,
                ha="center",
                va="center",
                fontsize=15,
            )
            self.chart_canvas.draw_idle()
            return
        grid = self.figure.add_gridspec(
            2,
            1,
            height_ratios=(3.2, 1.0),
            hspace=0.36,
            left=0.075,
            right=0.985,
            top=0.92,
            bottom=0.11,
        )
        ax = self.figure.add_subplot(grid[0])
        ax2 = self.figure.add_subplot(grid[1])
        for axis in (ax, ax2):
            axis.set_facecolor(PANEL)
            axis.tick_params(colors=MUTED, labelsize=10.5)
            for spine in axis.spines.values():
                spine.set_color(BORDER)
            axis.grid(
            True, color=BORDER_SOFT, linewidth=0.6, alpha=0.85,
            linestyle=(0, (3, 3)),
        )
        first_curve = snapshot.accounts[0].equity_curve
        if not first_curve:
            ax.text(0.5, 0.5, "暂无净值曲线", transform=ax.transAxes, color=MUTED, ha="center")
            self.chart_canvas.draw_idle()
            return
        excess_mode = self.chart_mode_var.get()
        initial_cash = float(snapshot.config.get("initial_cash_g", 10))
        times = [point.ts for point in first_curve]
        for account in snapshot.accounts:
            curve = account.equity_curve
            if len(curve) != len(times):
                times = [point.ts for point in curve]
            if excess_mode:
                values = [
                    point.return_pct
                    - (
                        (point.price / snapshot.start_price - 1.0) * 100.0
                        if snapshot.start_price
                        else 0.0
                    )
                    for point in curve
                ]
            else:
                values = [point.return_pct for point in curve]
            ax.plot(
                [snapshot.start_ts, *[point.ts for point in curve]],
                [0.0, *values],
                color=account.meta.color,
                linewidth=1.7,
                label=account.meta.name,
                solid_capstyle="round",
            )
        benchmark = [
            (point.price / snapshot.start_price - 1.0) * 100.0 if snapshot.start_price else 0.0
            for point in first_curve
        ]
        if excess_mode:
            ax.plot(
                [snapshot.start_ts, *[point.ts for point in first_curve]],
                [0.0, *[0.0 for _ in benchmark]],
                color="#93A4BA",
                linewidth=1.25,
                linestyle=(0, (4, 3)),
                label="买入持有基准 0%",
            )
        else:
            ax.plot(
                [snapshot.start_ts, *[point.ts for point in first_curve]],
                [0.0, *benchmark],
                color="#93A4BA",
                linewidth=1.25,
                linestyle=(0, (4, 3)),
                label=f"买入持有 {initial_cash:g}g",
            )
        ax.axhline(0.0, color=BORDER, linewidth=0.9)
        ax.set_title(
            "累计超额收益（策略 - 买入持有，%）"
            if excess_mode
            else "累计收益率（人民币权益，%）",
            color=TEXT,
            fontsize=13.5,
            loc="left",
            pad=8,
        )
        ax.set_ylabel("收益率 %", color=MUTED, fontsize=11)
        first_time = min(times[0], snapshot.start_ts)
        last_time = max(times[-1], snapshot.start_ts)
        span = last_time - first_time
        if span <= timedelta(days=1, hours=12):
            start_day = first_time.replace(hour=0, minute=0, second=0, microsecond=0)
            end_day = (last_time + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            ax.set_xlim(start_day, end_day - timedelta(minutes=1))
            ax.xaxis.set_major_locator(mdates.HourLocator(byhour=[0, 6, 12, 18]))
            same_day = first_time.date() == last_time.date()
            ax.xaxis.set_major_formatter(
                mdates.DateFormatter("%H:%M" if same_day else "%m-%d %H:%M")
            )
        elif span <= timedelta(days=14):
            interval = max(1, int(span.total_seconds() / 86400 / 5))
            ax.xaxis.set_major_locator(mdates.DayLocator(interval=interval))
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
        else:
            ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=5, maxticks=9))
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
        ax.legend(
            loc="upper left",
            ncol=3,
            frameon=False,
            fontsize=10.2,
            labelcolor=TEXT_SOFT,
            handlelength=1.8,
            columnspacing=1.1,
        )

        names = [account.meta.name for account in snapshot.accounts]
        profits = [
            account.equity_curve[-1].equity - account.initial_capital
            for account in snapshot.accounts
        ]
        colors = [account.meta.color for account in snapshot.accounts]
        if first_curve:
            last_price = first_curve[-1].price
            names.append(f"买入持有 {initial_cash:g}g")
            profits.append((last_price - snapshot.start_price) * initial_cash)
            colors.append("#93A4BA")
        positions = list(range(len(names)))
        bars = ax2.bar(positions, profits, width=0.58, color=colors, alpha=0.92)
        ax2.axhline(0.0, color=BORDER, linewidth=0.9)
        ax2.set_title(
            "各席位累计盈亏（人民币元，截至上一根已完成K线）",
            color=TEXT,
            fontsize=12.5,
            loc="left",
            pad=6,
        )
        ax2.set_xticks(positions)
        ax2.set_xticklabels(names, color=TEXT_SOFT, fontsize=10.4)
        ax2.yaxis.set_major_formatter(FuncFormatter(lambda value, _pos: f"{value:,.0f}"))
        ax2.grid(
            True, axis="y", color=BORDER_SOFT, linewidth=0.6, alpha=0.85,
            linestyle=(0, (3, 3)),
        )
        ax2.grid(False, axis="x")
        span = max(abs(value) for value in profits) if profits else 1.0
        for bar, value in zip(bars, profits):
            label_bbox = (
                dict(boxstyle="round,pad=0.18", facecolor=BG, edgecolor="none", alpha=0.85)
                if value < 0
                else None
            )
            ax2.annotate(
                f"{value:+,.2f} 元",
                xy=(bar.get_x() + bar.get_width() / 2, value),
                xytext=(0, 4),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=9.6,
                color=pnl_color(value),
                bbox=label_bbox,
                zorder=5,
            )
        ax2.set_ylim(min(0.0, min(profits) - span * 0.28), max(0.0, max(profits) + span * 0.28))
        self.chart_canvas.draw_idle()

    # ---------- trades ----------
    def _refresh_trades(self, snapshot: AppSnapshot, *, force: bool = False) -> None:
        selected = self.trade_filter.get()
        signature = (
            selected,
            tuple(
                (
                    account.meta.key,
                    len(account.trades),
                    account.trades[-1].trade_id if account.trades else 0,
                    account.trades[-1].ts if account.trades else None,
                )
                for account in snapshot.accounts
            ),
        )
        if not force and signature == self._trade_sig:
            return
        self._trade_sig = signature
        for item in self.trade_tree.get_children():
            self.trade_tree.delete(item)
        if not snapshot.accounts:
            self.trade_summary_label.configure(text="等待历史行情…")
            return
        max_buys = int(snapshot.config.get("max_buys_per_day", 5))
        max_sells = int(snapshot.config.get("max_sells_per_day", 5))
        accounts = list(snapshot.accounts)
        if selected != "全部大师":
            accounts = [account for account in accounts if account.meta.name == selected]
        if selected == "全部大师":
            total_profit = sum(account.profit_cny for account in snapshot.accounts)
            total_trades = sum(account.trades_count for account in snapshot.accounts)
            total_fees = sum(account.total_fees for account in snapshot.accounts)
            summary = (
                f"5派独立核算：合计盈亏 {fmt_money(total_profit, signed=True)}（仅作参考）"
                f" · 成交 {total_trades} 笔 · 手续费 {fmt_money(total_fees)}"
                f" · 每位大师每日买入/卖出各最多 {max_buys}/{max_sells} 笔"
            )
        else:
            account = accounts[0] if accounts else None
            if account is None:
                summary = f"{selected}：暂无数据"
            else:
                buys_today = sum(1 for trade in account.today_ops if trade.side == "BUY")
                sells_today = sum(1 for trade in account.today_ops if trade.side == "SELL")
                summary = (
                    f"{account.meta.name}：累计盈亏 {fmt_money(account.profit_cny, signed=True)}"
                    f" · 收益率 {fmt_pct(account.return_pct)} · 成交 {account.trades_count} 笔"
                    f" · 今日买 {buys_today}/{max_buys} 卖 {sells_today}/{max_sells}"
                    f" · 手续费 {fmt_money(account.total_fees)}"
                )
        self.trade_summary_label.configure(text=summary)
        trades = []
        for account in accounts:
            trades.extend(account.trades)
        trades.sort(key=lambda trade: (trade.ts, trade.trade_id), reverse=True)
        for trade in trades:
            account = snapshot.account(trade.strategy_key)
            strategy_name = account.meta.name if account else trade.strategy_key
            values = (
                trade.ts.strftime("%m-%d %H:%M"),
                trade.trade_day.strftime("%m-%d"),
                strategy_name,
                side_label(trade.side),
                f"{trade.price:.2f}",
                f"{trade.grams}",
                f"{trade.fee:.2f}",
                f"{trade.position_after}g",
                fmt_money(trade.realized_pnl, signed=True) if trade.side == "SELL" else "—",
                fmt_pct(trade.total_return_pct),
                trade.reason,
            )
            self.trade_tree.insert(
                "",
                "end",
                values=values,
                tags=("buy" if trade.side == "BUY" else "sell",),
            )

    # ---------- rules ----------
    def _refresh_rules(self, snapshot: AppSnapshot, *, force: bool = False) -> None:
        key = (
            snapshot.version,
            snapshot.start_price,
            snapshot.initial_capital,
            snapshot.start_ts,
            snapshot.end_ts,
            snapshot.accounts[0].meta.key if snapshot.accounts else None,
        )
        if not force and key == self._rules_key:
            return
        self._rules_key = key
        content = self._rules_content(snapshot)
        self.rules_text.configure(state="normal")
        self.rules_text.delete("1.0", "end")
        for tag, text in content:
            self.rules_text.insert("end", text, tag)
        self.rules_text.configure(state="disabled")
        self.rules_text.yview_moveto(0.0)

    def _rules_content(self, snapshot: AppSnapshot) -> list[tuple[str, str]]:
        cfg = self.config
        lines: list[tuple[str, str]] = []
        lines.append(("h", "一、数据与成交口径\n"))
        lines.append(
            (
                "body",
                "· 行情源：京东金融公开接口的浙商银行积存金（CZB-JCJ，productSku 1961543816）"
                "24 小时报价，以及同一产品的 5 分钟 OHLC K 线和日线；现价、指标、"
                "盯市和模拟成交都使用这一口径，不再混用沪金 AU0。本地 JSON 缓存用于断网兜底。\n"
                "· 计价单位：人民币元/克；现金、累计盈亏、手续费全部以人民币元计。\n"
                "· 运行方式：本轮四位投资大师从记忆起点开始向前模拟；更早的 5 分钟K线只用于指标预热，不成交、不计收益。\n"
                "· 行情归档：京东金融浙商积存金单次最多返回 3000 根 5 分钟K线（约 10 天）；"
                "程序把每次返回与本地归档合并并持续追加，历史不会被覆盖。\n"
                "· 大师记忆：每位大师各自保留账户、成交、逐日权益和最近决策；"
                "重启后从同一起点恢复同一账本，账本写入 data/masters/。\n"
                "· 交易时段限制：仅周一至周五 08:30–12:00、13:30–17:30 允许模拟成交；"
                "其他时间只展示策略倾向、最新成交和提醒，不买不卖。\n"
                "· 浙商银行积存金产品信息显示报价时段为 00:00–23:59；遇到银行系统维护、"
                "法定节假日或京东接口停报时，球面保留最后价，策略不会用旧价伪造新K线。"
                "模拟成交时段仍受上面的用户交易时段限制。\n",
            )
        )
        if snapshot.accounts:
            lines.append(
                (
                    "body",
                    f"· 记忆起点：{fmt_datetime(snapshot.start_ts)}，"
                    f"起点价 {fmt_price(snapshot.start_price)} 元/克；"
                    f"{'当前运行至 ' + fmt_datetime(snapshot.end_ts) if snapshot.end_ts > snapshot.start_ts else '等待首根5分钟K线'}。\n"
                    f"· 初始账户：现金 {float(cfg.get('initial_cash_g', 10)):g}g × 起点价 = "
                    f"{fmt_money(snapshot.initial_capital)}；初始持仓 "
                    f"{float(cfg.get('initial_position_g', 0)):g}g；"
                    f"初始权益 {fmt_money(snapshot.initial_capital)}。\n"
                    f"· 收益率 = (现金 + 持仓 × 最新价 - 初始权益) ÷ 初始权益；"
                    "累计盈亏 = 现金 + 持仓 × 最新价 - 初始权益（人民币元）。\n"
                    f"· 买入持有基准按 initial_cash_g={float(cfg.get('initial_cash_g', 10)):g}g "
                    "从起点价计算；卡片主数字显示策略累计收益率减去同期买入持有收益率，"
                    "策略原始累计收益率保留在卡片副行和图表切换里。\n"
                    "· 5日超额 = 策略5日收益率 - 买入持有5日收益率；"
                    "买入持有5日收益率用5个自然日前的基准价计算。\n"
                    "· 每日收益 = 当日最新权益 ÷ 上一自然日收盘权益 - 1；首日以初始权益为基准；"
                    "每根 5 分钟K线收盘后更新，并写入各大师账本。\n",
                )
            )
        else:
            lines.append(("body", "· 历史行情尚未加载完成，初始账户与收益会在数据到达后显示。\n"))
        lines.append(
            (
                "body",
                f"· 成交模型：以 5 分钟K线收盘价模拟成交；单笔允许 "
                f"{'/'.join(str(int(value)) for value in cfg.get('order_grams', [1, 2, 3]))}g；"
                f"持仓上限 {cfg.get('max_position_g', 10)}g；每位大师每个交易日买入最多 "
                f"{cfg.get('max_buys_per_day', 5)} 笔、卖出最多 "
                f"{cfg.get('max_sells_per_day', 5)} 笔；不计滑点。\n"
                f"· 费用：买入不收手续费；卖出按成交额的 {float(cfg.get('sell_fee_rate', 0.004)) * 100:.2f}% "
                "收取手续费，从卖出所得中扣除。\n"
                "· 订单按自然日分别统计买入和卖出次数；夜盘K线仍参与指标计算，但非交易时段不成交。\n"
                "· 四位投资大师各自独立账户、独立人民币盈亏，互不共享现金与持仓；不支持融资，"
                "现金不足的买入信号会被拦截。\n"
                "· 当前倾向来自最新一根已收盘的 5 分钟K线；实时价只用于盯市展示，"
                "不参与成交，也不会使用未来数据。\n"
                "· 今日金价每10秒采样一次，写入 data/intraday/ 下的CSV；启动时用当日"
                "浙商积存金 5 分钟K线回补。四级3交易日金价页取最近3个有行情的交易日，"
                "只取周一至周五，周末不进入窗口；3个交易日按每日00:00–24:00串成一条连续曲线，"
                "今日用10秒采样，前两日用归档5分钟K线补齐。\n"
                "· 页面层级：一级是悬浮球；单击展开二级小面板；悬停二级出现三级席位榜；点击二级或三级打开四级策略台。\n"
                "· 二级小面板只显示近5日超额收益最高的投资大师及今日操作；三级显示全部四位大师的近5日超额收益、当前态度和今日操作。\n"
                "· 近5日收益率 = 当前权益 ÷ 5个自然日前权益 - 1；当前态度由最新5分钟信号和持仓推导，"
                "取值为观望、看多、看跌、准备买入、准备卖出。\n"
                "· 点击悬浮球可收起小面板；有新成交时会弹出提醒。\n",
            )
        )
        lines.append(("h", "\n二、四位投资大师\n"))
        for index, meta in enumerate(STRATEGY_METAS, start=1):
            lines.append(("sub", f"{index}. {meta.name}（{meta.school}）\n"))
            lines.append(("body", f"{meta.rule}\n\n"))
        lines.append(("h", "三、手续费与仓位如何影响策略\n"))
        lines.append(
            (
                "body",
                f"· 卖出一次的成本是成交额的 {float(cfg.get('sell_fee_rate', 0.004)) * 100:.2f}%。"
                "一次买入再卖出的保本涨幅约 0.402%，所以高频、神经网络等策略要求盈利目标高于这笔卖出费；"
                "超跌派在极低位置分批买；神经网络派只在模型预测站上阈值时做多，其余时间空仓；"
                "网格每 0.80% 加一格、成本反弹 1.00% 才止盈，留出约 0.60% 的净利空间。\n"
                f"· 满仓 {cfg.get('max_position_g', 10)}g 后不再响应买入倾向，空仓时不再响应卖出倾向；"
                "买入或卖出次数达到当日上限后，该方向的剩余信号只展示、不成交。\n",
            )
        )
        lines.append(("h", "\n四、模拟盘声明\n"))
        lines.append(
            (
                "warn",
                "所有买卖建议、成交与收益均为账本化模拟推演，不构成投资建议，也不代表未来收益。"
                "实际交易还会遇到滑点、流动性、交易时段和费用差异。\n",
            )
        )
        return lines

    # ---------- helpers ----------
    def _valuation_price(self, snapshot: AppSnapshot) -> float | None:
        if snapshot.quote is not None:
            return snapshot.quote.price
        if snapshot.accounts:
            curve = snapshot.accounts[0].equity_curve
            if curve:
                return curve[-1].price
        return None

    @staticmethod
    def _short(text: str, limit: int) -> str:
        return text if len(text) <= limit else text[: limit - 1] + "…"
