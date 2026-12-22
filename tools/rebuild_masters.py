#!/usr/bin/env python3
"""从指定起点重建四位投资大师的持久账本。

运行前必须退出正在运行的金宝。旧账本会完整备份到 data/backups/，
不会被删除。示例：
    python -X utf8 tools/rebuild_masters.py --start "2026-12-14 09:00"
"""

from __future__ import annotations

import argparse
import ctypes
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gold_pet.config import cache_dir, load_config, masters_dir  # noqa: E402
from gold_pet.data_source import data_source_from_config  # noqa: E402
from gold_pet.engine import TradingEngine  # noqa: E402
from gold_pet.masters import MasterMemory, _atomic_write_json  # noqa: E402

BALL_TITLE = "金宝 · 一级金价悬浮球"


def app_is_running() -> bool:
    if sys.platform != "win32":
        return False
    return bool(ctypes.windll.user32.FindWindowW(None, BALL_TITLE))


def unique_backup_dir() -> Path:
    root = ROOT / "data" / "backups"
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = root / f"masters_before_{stamp}"
    index = 1
    while candidate.exists():
        candidate = root / f"masters_before_{stamp}_{index}"
        index += 1
    return candidate


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--start",
        required=True,
        help='记忆起点，ISO 时间，例如 "2026-12-14 09:00"',
    )
    parser.add_argument(
        "--price",
        type=float,
        default=None,
        help="起点价；省略时用起点后第一根 5 分钟 K 线的开盘价",
    )
    parser.add_argument("--dry-run", action="store_true", help="只预览，不写文件和备份")
    args = parser.parse_args()

    if app_is_running():
        raise SystemExit("金宝正在运行。请先通过右键菜单退出，再重建账本。")

    config = load_config()
    start = datetime.fromisoformat(args.start.replace(" ", "T")).replace(microsecond=0)
    data_source = data_source_from_config(config, cache_dir())
    cached_bars = data_source.load_bars_cache(5)
    cached_daily = data_source.load_daily_cache()
    if not cached_bars or not cached_bars[0]:
        print("本地没有 5 分钟 K 线归档，先从行情源下载……")
        bars = data_source.fetch_bars(5)
        data_source.save_bars_cache(bars, 5)
    else:
        bars = cached_bars[0]
    if not cached_daily or not cached_daily[0]:
        print("本地没有日线归档，先从行情源下载……")
        daily = data_source.fetch_daily()
        data_source.save_daily_cache(daily)
    else:
        daily = cached_daily[0]
    first_bar = next((bar for bar in bars if bar.ts > start), None)
    if first_bar is None:
        raise SystemExit(f"归档中没有晚于 {start} 的 5 分钟 K 线。")
    price = float(args.price) if args.price is not None else float(first_bar.open)
    if price <= 0:
        raise SystemExit("起点价必须大于 0。")

    engine = TradingEngine(
        config=config,
        bars=bars,
        daily=daily,
        now=datetime.now(),
        inception_ts=start,
        inception_price=price,
    )
    print(f"起点: {start}  价格: {price}")
    print(
        f"归档: {len(bars)} 根，{bars[0].ts} ~ {bars[-1].ts}；"
        f"实际处理到 {engine.last_processed_ts}"
    )
    for key, account in engine.accounts.items():
        buys = sum(trade.side == "BUY" for trade in account.trades)
        sells = sum(trade.side == "SELL" for trade in account.trades)
        equity = (
            account.equity_curve[-1].equity
            if account.equity_curve
            else account.initial_capital
        )
        print(
            f"  {key:8s} 成交 {len(account.trades):3d} 笔"
            f"（买 {buys} / 卖 {sells}） 权益 {equity:.2f}"
        )
    if args.dry_run:
        print("dry-run，未写文件。")
        return 0

    old_dir = masters_dir()
    backup = unique_backup_dir()
    if old_dir.exists():
        shutil.copytree(old_dir, backup)
        print(f"旧账本已备份: {backup}")
    else:
        print("没有旧账本，跳过备份。")

    inception = {
        "version": 1,
        "symbol": str(config.get("symbol", "")),
        "display_name": str(config.get("display_name", "")),
        "inception_ts": start.isoformat(),
        "inception_price": price,
        "initial_cash_g": float(config.get("initial_cash_g", 10.0)),
        "initial_position_g": float(config.get("initial_position_g", 0.0)),
        "initial_capital": (
            float(config.get("initial_cash_g", 10.0))
            + float(config.get("initial_position_g", 0.0))
        )
        * price,
    }
    _atomic_write_json(old_dir / "inception.json", inception)
    MasterMemory(old_dir).sync(engine, saved_at=datetime.now())
    print(f"新起点已写入: {old_dir / 'inception.json'}")
    print(f"四位大师账本已重建: {old_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
