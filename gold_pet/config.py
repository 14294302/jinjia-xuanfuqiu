from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

BAR_MINUTES = 5

DEFAULT_CONFIG: dict[str, Any] = {
    "symbol": "CZB",
    "quote_code": "nf_AU0",
    "realtime_source": "jd_zheshang",
    "spot_quote_code": "hf_XAU",
    "fx_quote_code": "USDCNY",
    "spot_display_name": "伦敦金现折算",
    "xau_cny_conversion": 0.03215,
    "product_sku": "1961543816",
    "gold_code": "CZB-JCJ",
    "display_name": "浙商银行积存金",
    "unit": "元/克",
    "history_days": 30,
    "poll_quote_sec": 3,
    "poll_bars_sec": 20,
    "poll_daily_sec": 1800,
    "max_buys_per_day": 5,
    "max_sells_per_day": 5,
    "entry_cooldown_minutes": 0,
    "sell_fee_rate": 0.004,
    "trade_grams": 1,
    "order_grams": [1, 2, 3],
    "max_position_g": 10,
    "daily_trade_limit": 10,
    "initial_cash_g": 10.0,
    "initial_position_g": 0.0,
}


def project_root() -> Path:
    """项目根目录（含 main.py 与 gold_pet/ 的那一层）。"""
    return Path(__file__).resolve().parent.parent


def load_config(path: Path | None = None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg_path = path or (project_root() / "config.json")
    if cfg_path.exists():
        try:
            user_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(user_cfg, dict):
                for key, value in user_cfg.items():
                    if key in cfg:
                        cfg[key] = value
        except (OSError, ValueError):
            pass
    return cfg


def cache_dir() -> Path:
    path = project_root() / "data" / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def intraday_dir() -> Path:
    path = project_root() / "data" / "intraday"
    path.mkdir(parents=True, exist_ok=True)
    return path


def masters_dir() -> Path:
    path = project_root() / "data" / "masters"
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_dir() -> Path:
    path = project_root() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
