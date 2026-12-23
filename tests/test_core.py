from __future__ import annotations

import json
import sys
import tempfile
import unittest
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gold_pet.config import cache_dir, load_config  # noqa: E402
from gold_pet.controller import GoldPetController  # noqa: E402
from gold_pet.data_source import (  # noqa: E402
    GoldDataSource,
    data_source_from_config,
    parse_bar_payload,
    parse_daily_payload,
    parse_quote_fields,
    parse_spot_quote_text,
    parse_zheshang_kline_payload,
    parse_zheshang_quote_payload,
)
from gold_pet.engine import TradingEngine  # noqa: E402
from gold_pet.intraday import IntradayRecorder  # noqa: E402
from gold_pet.market import (  # noqa: E402
    in_trading_window,
    market_status,
    session_name,
    trade_day_for,
    trading_status,
)
from gold_pet.masters import MasterMemory  # noqa: E402
from gold_pet.models import Bar, IntradayPoint, Quote, Signal  # noqa: E402
from gold_pet.pet_render import (  # noqa: E402
    BALL_KEY_COLOR,
    BALL_SIZE,
    STRATEGY_POPUP_W,
    WINDOW_H,
    WINDOW_W,
    render_ball,
    render_pet,
    render_strategy_panel,
)
from gold_pet.state import _account_attitude, make_snapshot  # noqa: E402
from gold_pet.strategies import STRATEGY_METAS  # noqa: E402


class MarketTimeTest(unittest.TestCase):
    def test_trade_day_mapping(self) -> None:
        # 周二凌晨属于周一晚盘，但交易日是周二
        self.assertEqual(trade_day_for(datetime(2026, 12, 22, 1, 0)), date(2026, 12, 22))
        # 周五夜盘与周六凌晨都属于下周一
        self.assertEqual(trade_day_for(datetime(2026, 12, 25, 21, 30)), date(2026, 12, 28))
        self.assertEqual(trade_day_for(datetime(2026, 12, 26, 1, 0)), date(2026, 12, 28))
        # 周一白天属于周一
        self.assertEqual(trade_day_for(datetime(2026, 12, 21, 9, 0)), date(2026, 12, 21))
        # 周一收盘后仍归周一交易日，20:30 后才切到周二
        self.assertEqual(trade_day_for(datetime(2026, 12, 21, 19, 0)), date(2026, 12, 21))
        self.assertEqual(trade_day_for(datetime(2026, 12, 21, 21, 0)), date(2026, 12, 22))

    def test_sessions(self) -> None:
        self.assertEqual(session_name(datetime(2026, 12, 22, 10, 0)), "日盘")
        self.assertIsNone(session_name(datetime(2026, 12, 22, 12, 0)))
        self.assertEqual(session_name(datetime(2026, 12, 22, 21, 0)), "夜盘")
        self.assertEqual(session_name(datetime(2026, 12, 22, 2, 0)), "夜盘")
        self.assertEqual(session_name(datetime(2026, 12, 26, 2, 0)), "夜盘")
        self.assertIsNone(session_name(datetime(2026, 12, 21, 2, 0)))

    def test_market_status_stale_quote(self) -> None:
        status, is_open = market_status(
            datetime(2026, 12, 22, 10, 0), datetime(2026, 12, 22, 9, 50)
        )
        self.assertFalse(is_open)
        self.assertIn("延迟", status)
        status, is_open = market_status(
            datetime(2026, 12, 22, 10, 0), datetime(2026, 12, 22, 9, 59, 30)
        )
        self.assertTrue(is_open)
        self.assertIn("交易中", status)

    def test_user_trading_window(self) -> None:
        self.assertTrue(in_trading_window(datetime(2026, 12, 22, 8, 30)))
        self.assertTrue(in_trading_window(datetime(2026, 12, 22, 12, 0)))
        self.assertFalse(in_trading_window(datetime(2026, 12, 22, 12, 1)))
        self.assertFalse(in_trading_window(datetime(2026, 12, 22, 13, 29)))
        self.assertTrue(in_trading_window(datetime(2026, 12, 22, 13, 30)))
        self.assertTrue(in_trading_window(datetime(2026, 12, 22, 17, 30)))
        self.assertFalse(in_trading_window(datetime(2026, 12, 22, 17, 31)))
        self.assertFalse(in_trading_window(datetime(2026, 12, 26, 10, 0)))

    def test_trading_status_view_only_outside_window(self) -> None:
        status, live, window_open, can_trade = trading_status(
            datetime(2026, 12, 22, 10, 0), datetime(2026, 12, 22, 9, 59, 30)
        )
        self.assertTrue(live)
        self.assertTrue(window_open)
        self.assertTrue(can_trade)
        self.assertIn("交易中", status)
        status, live, window_open, can_trade = trading_status(
            datetime(2026, 12, 22, 21, 0), datetime(2026, 12, 22, 20, 59, 30)
        )
        self.assertTrue(live)
        self.assertFalse(window_open)
        self.assertFalse(can_trade)
        self.assertIn("仅查看", status)
        status, live, window_open, can_trade = trading_status(
            datetime(2026, 12, 22, 11, 45), datetime(2026, 12, 22, 11, 30)
        )
        self.assertFalse(live)
        self.assertTrue(window_open)
        self.assertTrue(can_trade)
        self.assertIn("交易时段", status)
        self.assertNotIn("休市", status)
        status, live, window_open, can_trade = trading_status(
            datetime(2026, 12, 22, 15, 30), None
        )
        self.assertFalse(live)
        self.assertTrue(window_open)
        self.assertTrue(can_trade)
        self.assertIn("交易时段", status)


    def test_continuous_status_keeps_24h_label(self) -> None:
        status, live, window_open, can_trade = trading_status(
            datetime(2026, 12, 22, 16, 10),
            datetime(2026, 12, 22, 16, 9, 30),
            continuous=True,
        )
        self.assertTrue(live)
        self.assertTrue(window_open)
        self.assertTrue(can_trade)
        self.assertEqual(status, "交易中 · 24h")
        status, live, window_open, can_trade = trading_status(
            datetime(2026, 12, 22, 15, 30),
            datetime(2026, 12, 22, 15, 29, 30),
            continuous=True,
        )
        self.assertTrue(live)
        self.assertTrue(window_open)
        self.assertTrue(can_trade)
        self.assertEqual(status, "交易中 · 24h")
        status, live, window_open, can_trade = trading_status(
            datetime(2026, 12, 22, 18, 0),
            datetime(2026, 12, 22, 17, 59, 30),
            continuous=True,
        )
        self.assertTrue(live)
        self.assertFalse(window_open)
        self.assertFalse(can_trade)
        self.assertEqual(status, "仅查看 · 24h")


class IntradayRecorderTest(unittest.TestCase):
    DATA_DIR = ROOT / "tests" / "_intraday_data"

    def setUp(self) -> None:
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _quote(now: datetime, price: float = 790.5) -> Quote:
        return Quote(
            name="测试",
            price=price,
            open=0.0,
            high=0.0,
            low=0.0,
            prev_settlement=0.0,
            bid=0.0,
            ask=0.0,
            volume=0.0,
            open_interest=0.0,
            quote_time=now,
            source="test",
            fetched_at=now,
        )

    @staticmethod
    def _fresh_file(symbol: str, day: date) -> Path:
        path = IntradayRecorderTest.DATA_DIR / f"{symbol}_{day.isoformat()}.csv"
        if path.exists():
            path.unlink()
        return path

    def test_sampling_every_ten_seconds(self) -> None:
        path = self._fresh_file("TEST_SAMPLE", date(2026, 12, 22))
        recorder = IntradayRecorder(self.DATA_DIR, symbol="TEST_SAMPLE", sample_seconds=10)
        start = datetime(2026, 12, 22, 10, 0, 0)
        quote = self._quote(start)
        self.assertTrue(recorder.update(now=start, quote=quote, bars=[], monotonic_value=0))
        self.assertFalse(
            recorder.update(
                now=start + timedelta(seconds=5), quote=quote, bars=[], monotonic_value=5
            )
        )
        self.assertTrue(
            recorder.update(
                now=start + timedelta(seconds=11), quote=quote, bars=[], monotonic_value=11
            )
        )
        self.assertEqual(len(recorder.points), 2)
        self.assertIsNotNone(recorder.csv_path)
        rows = path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(rows), 3)  # header + 2 points

    def test_bar_backfill_only_uses_today_and_past(self) -> None:
        self._fresh_file("TEST_BACKFILL", date(2026, 12, 22))
        recorder = IntradayRecorder(self.DATA_DIR, symbol="TEST_BACKFILL")
        now = datetime(2026, 12, 22, 11, 0, 0)
        bars = [
            Bar(datetime(2026, 12, 22, 9, 0), 789, 791, 788, 790),
            Bar(datetime(2026, 12, 22, 10, 0), 790, 792, 789, 791),
            Bar(datetime(2026, 12, 22, 12, 0), 791, 793, 790, 792),
            Bar(datetime(2026, 12, 23, 0, 0), 792, 794, 791, 793),
        ]
        recorder.update(now=now, quote=None, bars=bars, monotonic_value=0)
        self.assertEqual(
            [point.ts for point in recorder.points],
            [datetime(2026, 12, 22, 9, 0), datetime(2026, 12, 22, 10, 0)],
        )


class ParseTest(unittest.TestCase):
    def test_quote_fields(self) -> None:
        fields = [
            "黄金连续",
            "105836",
            "786.840",
            "795.900",
            "780.280",
            "0.000",
            "781.760",
            "781.800",
            "781.780",
            "0.000",
            "790.320",
            "6",
            "2",
            "170446.000",
            "204884",
            "沪",
            "黄金",
            "2026-12-22",
            "1",
        ]
        now = datetime(2026, 12, 22, 11, 0, 0)
        quote = parse_quote_fields(fields, symbol="AU0", fetched_at=now)
        self.assertAlmostEqual(quote.price, 781.78)
        self.assertAlmostEqual(quote.prev_settlement, 790.32)
        self.assertAlmostEqual(quote.high, 795.90)
        self.assertEqual(quote.quote_time, datetime(2026, 12, 22, 10, 58, 36))
        self.assertAlmostEqual(quote.change, 781.78 - 790.32)

    def test_spot_quote_conversion(self) -> None:
        text = (
            'var hq_str_hf_XAU="3594.52,3618.680,3594.52,3594.87,3629.84,'
            '3588.97,15:47:00,3618.68,3620.14,0,0,0,2026-12-22,'
            '伦敦金（现货黄金）";\n'
            'var hq_str_USDCNY="15:47:01,6.7090,6.7092,6.7066,42,'
            '6.7065,6.7105,6.7063,6.7097,美元人民币,2026-12-22";'
        )
        now = datetime(2026, 12, 22, 15, 50, 0)
        quote = parse_spot_quote_text(text, now=now)
        factor = 6.7097 * 0.03215
        self.assertAlmostEqual(quote.price, 3594.52 * factor)
        self.assertAlmostEqual(quote.high, 3629.84 * factor)
        self.assertAlmostEqual(quote.low, 3588.97 * factor)
        self.assertAlmostEqual(quote.prev_settlement, 3618.68 * factor)
        self.assertAlmostEqual(quote.open, 3620.14 * factor)
        self.assertEqual(quote.quote_time, datetime(2026, 12, 22, 15, 47, 0))
        self.assertEqual(quote.name, "伦敦金现折算")
        self.assertEqual(quote.source, "sina_xau_cny")

    def test_zheshang_quote_payload(self) -> None:
        now = datetime(2026, 12, 22, 16, 10, 0)
        payload = {
            "resultCode": 0,
            "resultData": {
                "code": "0000",
                "data": {
                    "name": "浙商银行积存金",
                    "lastPrice": 776.81,
                    "openPrice": 784.91,
                    "highPrice": 785.51,
                    "lowPrice": 776.26,
                    "preClose": 784.95,
                    "tradeVol": 1,
                    "tradeDateTime": {
                        "year": 2026,
                        "monthValue": 12,
                        "dayOfMonth": 22,
                        "hour": 16,
                        "minute": 6,
                        "second": 6,
                    },
                },
            },
        }
        quote = parse_zheshang_quote_payload(payload, now=now)
        self.assertAlmostEqual(quote.price, 776.81)
        self.assertAlmostEqual(quote.prev_settlement, 784.95)
        self.assertAlmostEqual(quote.high, 785.51)
        self.assertAlmostEqual(quote.low, 776.26)
        self.assertEqual(quote.quote_time, datetime(2026, 12, 22, 16, 6, 6))
        self.assertEqual(quote.name, "浙商银行积存金")
        self.assertEqual(quote.source, "jd_zheshang")
        self.assertLess(quote.change_pct, 0)

    def test_zheshang_kline_payload(self) -> None:
        payload = {
            "resultCode": 0,
            "resultData": {
                "code": "00000000",
                "data": {
                    "dots": [
                        {
                            "tradeDateTime": "2026-12-22T16:00:00",
                            "openPrice": 777.34,
                            "highPrice": 777.89,
                            "lowPrice": 777.19,
                            "closePrice": 777.66,
                            "preClose": 777.35,
                            "tradeVol": 1,
                        },
                        {
                            "tradeDateTime": "2026-12-22T16:05:00",
                            "openPrice": 777.61,
                            "highPrice": 777.70,
                            "lowPrice": 776.40,
                            "closePrice": 776.49,
                            "preClose": 777.66,
                            "tradeVol": 0,
                        },
                    ]
                },
            },
        }
        now = datetime(2026, 12, 22, 16, 10, 0)
        bars = parse_zheshang_kline_payload(payload, now=now)
        self.assertEqual(len(bars), 2)
        self.assertEqual(bars[0].ts, datetime(2026, 12, 22, 16, 0))
        self.assertAlmostEqual(bars[1].close, 776.49)
        daily = parse_zheshang_kline_payload(payload, now=now, daily=True)
        self.assertEqual([bar.day.isoformat() for bar in daily], ["2026-12-22"])
        self.assertAlmostEqual(daily[0].settlement, 777.66)

    def test_forming_bar_is_excluded(self) -> None:
        payload = [
            {"d": "2026-12-22 10:45:00", "o": "782", "h": "783", "l": "781", "c": "782.5", "v": "10", "p": "1"},
            {"d": "2026-12-22 11:00:00", "o": "782", "h": "783", "l": "781", "c": "782.8", "v": "20", "p": "1"},
            {"d": "2026-12-22 11:15:00", "o": "782", "h": "783", "l": "781", "c": "782.9", "v": "30", "p": "1"},
        ]
        # 10:58 时 11:00/11:15 两根K线尚未收盘
        bars = parse_bar_payload(payload, now=datetime(2026, 12, 22, 10, 58, 0))
        self.assertEqual([bar.ts.strftime("%H:%M") for bar in bars], ["10:45"])
        # 11:05 时 11:00 已收盘，11:15 仍在形成
        bars = parse_bar_payload(payload, now=datetime(2026, 12, 22, 11, 5, 0))
        self.assertEqual([bar.ts.strftime("%H:%M") for bar in bars], ["10:45", "11:00"])
        # 足够晚时三根都已收盘
        bars = parse_bar_payload(payload, now=datetime(2026, 12, 22, 11, 17, 0))
        self.assertEqual(
            [bar.ts.strftime("%H:%M") for bar in bars], ["10:45", "11:00", "11:15"]
        )

    def test_daily_sorting(self) -> None:
        payload = [
            {"d": "2026-12-21", "o": "791.1", "h": "798.8", "l": "785.62", "c": "790.66", "v": "1", "p": "2", "s": "790.32"},
            {"d": "2026-12-18", "o": "798.5", "h": "805.0", "l": "792.82", "c": "794.08", "v": "1", "p": "2", "s": "797.54"},
        ]
        rows = parse_daily_payload(payload)
        self.assertEqual([row.day for row in rows], [date(2026, 12, 18), date(2026, 12, 21)])
        self.assertAlmostEqual(rows[-1].settlement, 790.32)


def _load_history() -> tuple[object, list, list, object]:
    ds = data_source_from_config(load_config(), cache_dir())
    cached_bars = ds.load_bars_cache(5)
    cached_daily = ds.load_daily_cache()
    cached_quote = ds.load_quote_cache()
    if not cached_bars or not cached_daily:
        bars = ds.fetch_bars(5)
        daily = ds.fetch_daily()
    else:
        bars = cached_bars[0]
        daily = cached_daily[0]
    quote = cached_quote[0] if cached_quote else None
    return ds, bars, daily, quote


class EngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = load_config()
        cls.ds, cls.bars, cls.daily, cls.quote = _load_history()
        cls.now = cls.bars[-1].ts + timedelta(minutes=1)
        cls.engine = TradingEngine(config=cls.cfg, bars=cls.bars, daily=cls.daily, now=cls.now)

    def test_new_strategy_roster(self) -> None:
        self.assertEqual(
            [meta.key for meta in STRATEGY_METAS],
            ["grid", "oversold", "hft", "control"],
        )
        self.assertEqual(
            [meta.name for meta in STRATEGY_METAS],
            ["网格波段派", "极端超跌派", "高频短线派", "短视散户对照组"],
        )

    def test_new_feature_columns(self) -> None:
        features = self.engine.features
        self.assertIsNotNone(features.bb_lower[-1])
        self.assertIsNotNone(features.bb_mid[-1])
        self.assertIsNotNone(features.mean24[-1])
        self.assertIsNotNone(features.daily_ma20[-1])
        self.assertIsNotNone(features.daily_macd_hist[-1])
        self.assertIsInstance(features.daily_ma20_up[-1], bool)
        self.assertIsInstance(features.daily_macd_up[-1], bool)
        self.assertEqual(len(features.day_high), len(self.bars))
        self.assertEqual(len(features.day_low), len(self.bars))
        self.assertEqual(len(features.day_open), len(self.bars))
        self.assertGreaterEqual(features.day_high[-1], features.day_low[-1])
        self.assertGreater(features.day_open[-1], 0.0)

    def test_control_stays_one_gram_short_horizon(self) -> None:
        control = self.engine.accounts["control"]
        self.assertTrue(control.trades)
        self.assertTrue(all(trade.grams == 1 for trade in control.trades))
        self.assertTrue(any(trade.side == "BUY" for trade in control.trades))
        buys_by_day: dict[date, int] = defaultdict(int)
        for trade in control.trades:
            if trade.side == "BUY":
                buys_by_day[trade.trade_day] += 1
        complete_days = [
            day
            for day in buys_by_day
            if date(2026, 12, 14) <= day < self.now.date()
        ]
        for day in complete_days:
            self.assertGreaterEqual(
                buys_by_day[day],
                2,
                f"对照组 {day} 只有 {buys_by_day[day]} 笔买入，至少应有两三笔",
            )

    def test_hft_is_not_gutted_to_single_trade(self) -> None:
        hft = self.engine.accounts["hft"]
        sells = [trade for trade in hft.trades if trade.side == "SELL"]
        self.assertGreaterEqual(
            len(sells),
            2,
            "高频短线派至少要有两个卖出回合，不能退化成单笔低频策略",
        )
        buy_days = {trade.trade_day for trade in hft.trades if trade.side == "BUY"}
        for sell in sells:
            self.assertIn(sell.trade_day, buy_days, "HFT 必须日内平仓")

    def test_five_independent_accounts(self) -> None:
        self.assertEqual(len(self.engine.accounts), 4)
        for account in self.engine.accounts.values():
            self.assertEqual(account.initial_capital, self.engine.initial_capital)
            self.assertEqual(
                account.initial_capital,
                self.cfg["initial_cash_g"] * self.engine.start_price,
            )

    def test_order_policy_matches_requested_limits(self) -> None:
        self.assertEqual(self.cfg["initial_cash_g"], 10.0)
        self.assertEqual(self.cfg["max_position_g"], 10)
        self.assertEqual(self.cfg["order_grams"], [1, 2, 3])
        self.assertEqual(self.cfg["max_buys_per_day"], 5)
        self.assertEqual(self.cfg["max_sells_per_day"], 5)
        self.assertEqual(self.engine.max_buys_per_day, 5)
        self.assertEqual(self.engine.max_sells_per_day, 5)
        self.assertEqual(self.engine.order_grams, (1, 2, 3))

    def test_position_fee_and_daily_limit_invariants(self) -> None:
        cfg = self.cfg
        total_trades = 0
        for key, account in self.engine.accounts.items():
            total_trades += len(account.trades)
            position = cfg["initial_position_g"]
            cash = cfg["initial_cash_g"] * self.engine.start_price
            realized = 0.0
            fees = 0.0
            for index, trade in enumerate(account.trades, start=1):
                self.assertEqual(trade.trade_id, index)
                self.assertIn(trade.grams, cfg["order_grams"])
                if trade.side == "BUY":
                    self.assertEqual(trade.fee, 0.0)
                    cash -= trade.price * trade.grams
                    position += trade.grams
                    self.assertGreaterEqual(cash, -1e-6)
                    self.assertLessEqual(position, cfg["max_position_g"])
                else:
                    expected_fee = trade.price * trade.grams * cfg["sell_fee_rate"]
                    self.assertAlmostEqual(trade.fee, expected_fee, places=9)
                    expected_realized = (
                        (trade.price - trade.avg_cost_before) * trade.grams - trade.fee
                    )
                    self.assertAlmostEqual(trade.realized_pnl, expected_realized, places=6)
                    cash += trade.price * trade.grams - trade.fee
                    position -= trade.grams
                    self.assertGreaterEqual(position, 0)
                    realized += trade.realized_pnl
                    fees += trade.fee
                self.assertEqual(trade.position_after, position)
                self.assertAlmostEqual(trade.cash_after, cash, places=6)
                self.assertGreaterEqual(trade.ts, self.engine.bars[self.engine.start_index].ts)
                self.assertTrue(in_trading_window(trade.ts), f"{key} 在非交易时段成交")
                self.assertEqual(trade.ts.minute % 5, 0, f"{key} 成交时间不是5分钟整")
            counts: dict[date, int] = defaultdict(int)
            buy_counts: dict[date, int] = defaultdict(int)
            sell_counts: dict[date, int] = defaultdict(int)
            cooldown = timedelta(minutes=cfg["entry_cooldown_minutes"])
            for index, trade in enumerate(account.trades):
                counts[trade.trade_day] += 1
                if trade.side == "BUY":
                    buy_counts[trade.trade_day] += 1
                    if cfg["entry_cooldown_minutes"] > 0 and index > 0:
                        self.assertGreaterEqual(
                            trade.ts - account.trades[index - 1].ts,
                            cooldown,
                            f"{key} 在冷静期内再次买入",
                        )
                else:
                    sell_counts[trade.trade_day] += 1
            self.assertEqual(dict(counts), account.daily_counts)
            self.assertLessEqual(
                max(account.daily_counts.values(), default=0),
                cfg["daily_trade_limit"],
            )
            self.assertLessEqual(
                max(buy_counts.values(), default=0),
                cfg["max_buys_per_day"],
                f"{key} 当日买入超出上限",
            )
            self.assertLessEqual(
                max(sell_counts.values(), default=0),
                cfg["max_sells_per_day"],
                f"{key} 当日卖出超出上限",
            )
            self.assertAlmostEqual(account.realized_pnl, realized, places=6)
            self.assertAlmostEqual(account.total_fees, fees, places=6)
            last = account.equity_curve[-1]
            self.assertAlmostEqual(last.equity, account.cash + account.position * last.price, places=6)
            self.assertEqual(len(account.equity_curve), len(account.signals))
        self.assertGreater(total_trades, 0, "历史窗口没有产生任何交易，可能 K 线不完整")

    def test_daily_limit_and_position_cap_are_enforced(self) -> None:
        cfg = dict(self.cfg)
        cfg["daily_trade_limit"] = 1
        cfg["max_position_g"] = 1
        cfg["initial_cash_g"] = 1.0
        engine = TradingEngine(config=cfg, bars=self.bars, daily=self.daily, now=self.now)
        for account in engine.accounts.values():
            self.assertLessEqual(max(account.daily_counts.values(), default=0), 1)
            self.assertLessEqual(account.position, 1)
            for trade in account.trades:
                self.assertLessEqual(trade.position_after, 1)

    def test_causality_prefix(self) -> None:
        # 截断数据后只应丢失截断点之后的信号；之前的成交必须完全一致。
        cutoff_index = 600
        truncated = TradingEngine(
            config=self.cfg, bars=self.bars[:cutoff_index], daily=self.daily, now=self.now
        )
        cutoff = truncated.last_processed_ts
        for key, full_account in self.engine.accounts.items():
            full_trades = [(t.ts, t.side, t.price) for t in full_account.trades if t.ts <= cutoff]
            trunc_trades = [
                (t.ts, t.side, t.price) for t in truncated.accounts[key].trades
            ]
            self.assertEqual(full_trades, trunc_trades, key)

    def test_grid_take_profit_is_fee_aware(self) -> None:
        account = self.engine.accounts["grid"]
        sells = [trade for trade in account.trades if trade.side == "SELL"]
        self.assertGreater(len(sells), 0)
        for trade in sells:
            self.assertGreater(trade.realized_pnl, 0.0)

    def test_strategy_attitude_mapping(self) -> None:
        ts = datetime(2026, 12, 22, 10, 0)
        buy_waiting = Signal(
            strategy_key="hft",
            bar_ts=ts,
            bias="BUY",
            action="HOLD",
            grams=1,
            price=780.0,
            reason="金叉",
            executed=False,
            block_reason="非交易时段，仅展示",
        )
        sell_done = Signal(
            strategy_key="hft",
            bar_ts=ts,
            bias="SELL",
            action="SELL",
            grams=1,
            price=780.0,
            reason="死叉",
            executed=True,
        )
        hold = Signal(
            strategy_key="hft",
            bar_ts=ts,
            bias="HOLD",
            action="HOLD",
            grams=0,
            price=780.0,
            reason="等待",
        )
        self.assertEqual(_account_attitude(buy_waiting, 0), ("准备买入", "up"))
        self.assertEqual(_account_attitude(sell_done, 0), ("看跌", "down"))
        self.assertEqual(_account_attitude(hold, 2), ("看多", "up"))
        self.assertEqual(_account_attitude(hold, 0), ("观望", "flat"))
        self.assertEqual(_account_attitude(None, 0), ("观望", "flat"))

    def test_signals_outside_window_are_not_executed(self) -> None:
        for key, account in self.engine.accounts.items():
            for signal in account.signals:
                if signal.bias in ("BUY", "SELL") and not in_trading_window(signal.bar_ts):
                    self.assertFalse(signal.executed, f"{key} 非交易时段执行了信号")
                    self.assertIsNotNone(signal.block_reason)
                    self.assertTrue(signal.block_reason.startswith("非交易时段"))
                    self.assertEqual(signal.action, "HOLD")
        for account in self.engine.accounts.values():
            for trade in account.trades:
                self.assertTrue(in_trading_window(trade.ts))

    def test_snapshot_and_pet_render(self) -> None:
        points = (
            IntradayPoint(datetime(2026, 12, 22, 9, 0), 790.0, source="5m"),
            IntradayPoint(datetime(2026, 12, 22, 10, 0), 791.0, source="5m"),
        )
        snapshot = make_snapshot(
            engine=self.engine,
            quote=self.quote,
            config=self.cfg,
            now=self.now,
            loading=False,
            error=None,
            data_note="实时 · 新浪财经/东方财富",
            version=1,
            quote_seq=1,
            intraday_points=points,
            intraday_seq=2,
        )
        self.assertEqual(len(snapshot.accounts), 4)
        self.assertEqual(len(snapshot.intraday_points), 2)
        self.assertEqual(snapshot.intraday_seq, 2)
        self.assertTrue(snapshot.price_points_72h)
        self.assertEqual(len(snapshot.price_trading_days), 3)
        self.assertTrue(all(day.weekday() < 5 for day in snapshot.price_trading_days))
        self.assertTrue(
            all(
                point.ts.date() in snapshot.price_trading_days
                for point in snapshot.price_points_72h
            )
        )
        self.assertTrue(
            any(point.ts.date() < snapshot.now.date() for point in snapshot.price_points_72h)
        )
        self.assertEqual(len(snapshot.recent_trades), min(12, sum(len(a.trades) for a in snapshot.accounts)))
        returns = [account.return_pct for account in snapshot.accounts]
        self.assertEqual(snapshot.leader_key, snapshot.accounts[returns.index(max(returns))].meta.key)
        excess_5d = [account.return_5d_excess_pct for account in snapshot.accounts]
        self.assertEqual(
            snapshot.leader_5d_key,
            snapshot.accounts[excess_5d.index(max(excess_5d))].meta.key,
        )
        for account in snapshot.accounts:
            self.assertAlmostEqual(
                account.excess_return_pct,
                account.return_pct - snapshot.benchmark_return_pct,
            )
            self.assertAlmostEqual(
                account.return_5d_excess_pct,
                account.return_5d_pct - snapshot.benchmark_5d_return_pct,
            )
        for account in snapshot.accounts:
            self.assertIn(
                account.attitude,
                {"观望", "看多", "看跌", "准备买入", "准备卖出"},
            )
            self.assertTrue(all(op.trade_day == snapshot.current_trade_day for op in account.today_ops))
        image = render_pet(snapshot, self.now.replace(microsecond=0) + timedelta(seconds=1))
        self.assertEqual(image.size, (WINDOW_W, WINDOW_H))
        self.assertIsNotNone(image.getcolors(maxcolors=1_000_000))
        ball = render_ball(snapshot, self.now.replace(microsecond=0) + timedelta(seconds=1))
        self.assertEqual(ball.size, (BALL_SIZE, BALL_SIZE))
        key = tuple(int(BALL_KEY_COLOR[i : i + 2], 16) for i in (1, 3, 5))
        self.assertEqual(ball.getpixel((0, 0)), key)
        self.assertNotEqual(ball.getpixel((BALL_SIZE // 2, BALL_SIZE // 2)), key)
        popup = render_strategy_panel(snapshot)
        self.assertEqual(popup.size[0], STRATEGY_POPUP_W)
        self.assertGreater(popup.size[1], 100)
        self.assertIsNotNone(popup.getcolors(maxcolors=1_000_000))


class MasterMemoryTest(unittest.TestCase):
    @staticmethod
    def _bars() -> list[Bar]:
        start = datetime(2026, 12, 22, 9, 0)
        return [
            Bar(
                start + timedelta(minutes=5 * index),
                780.0 + index * 0.2,
                780.4 + index * 0.2,
                779.8 + index * 0.2,
                780.1 + index * 0.2,
            )
            for index in range(7)
        ]

    def test_inception_is_persistent_and_strictly_forward(self) -> None:
        cfg = load_config()
        bars = self._bars()
        inception_ts = datetime(2026, 12, 22, 9, 6)
        engine = TradingEngine(
            config=cfg,
            bars=bars,
            daily=[],
            now=datetime(2026, 12, 22, 9, 41),
            inception_ts=inception_ts,
            inception_price=781.0,
        )
        self.assertEqual(engine.account_start_ts, inception_ts)
        self.assertAlmostEqual(engine.start_price, 781.0)
        self.assertTrue(all(trade.ts > inception_ts for account in engine.accounts.values() for trade in account.trades))
        self.assertTrue(
            all(
                point.ts > inception_ts
                for account in engine.accounts.values()
                for point in account.equity_curve
            )
        )
        self.assertGreater(engine.last_processed_ts, inception_ts)

        with tempfile.TemporaryDirectory() as tmp:
            memory = MasterMemory(Path(tmp))
            first = memory.bootstrap(ts=inception_ts, price=781.0, config=cfg)
            second = memory.bootstrap(ts=datetime(2026, 12, 22, 10, 0), price=999.0, config=cfg)
            self.assertEqual(first.ts, second.ts)
            self.assertEqual(first.price, second.price)
            self.assertTrue((Path(tmp) / "inception.json").exists())

            memory.sync(engine, saved_at=datetime(2026, 12, 22, 9, 41))
            daily = json.loads((Path(tmp) / "daily_returns.json").read_text(encoding="utf-8"))
            self.assertEqual(daily["inception_ts"], inception_ts.isoformat())
            self.assertEqual(len(daily["accounts"]), 4)
            master = json.loads((Path(tmp) / "masters" / "hft.json").read_text(encoding="utf-8"))
            self.assertEqual(master["key"], "hft")
            self.assertEqual(master["inception"]["ts"], inception_ts.isoformat())
            self.assertTrue(master["daily"])
            self.assertTrue(master["daily"][0]["day"] == "2026-12-22")
            self.assertIn("recent_decisions", master)

    def test_archive_merge_keeps_older_bars(self) -> None:
        bars = self._bars()
        existing = bars[:4]
        incoming = [
            Bar(bars[3].ts, 1, 2, 0, 1.5),
            bars[4],
            bars[5],
        ]
        merged = GoldPetController._merge_bars(existing, incoming)
        self.assertEqual(len(merged), 6)
        self.assertEqual([bar.ts for bar in merged], sorted(bar.ts for bar in merged))
        self.assertAlmostEqual(merged[3].close, 1.5)
        self.assertEqual(merged[0].ts, existing[0].ts)

    def test_today_return_uses_previous_day_equity(self) -> None:
        cfg = load_config()
        engine = TradingEngine(
            config=cfg,
            bars=self._bars(),
            daily=[],
            now=datetime(2026, 12, 22, 9, 41),
            inception_ts=datetime(2026, 12, 22, 9, 6),
            inception_price=781.0,
        )
        now = datetime(2026, 12, 23, 10, 0)
        quote = Quote(
            name="测试",
            price=800.0,
            open=0.0,
            high=0.0,
            low=0.0,
            prev_settlement=0.0,
            bid=0.0,
            ask=0.0,
            volume=0.0,
            open_interest=0.0,
            quote_time=now,
            source="test",
            fetched_at=now,
        )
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
        for account in snapshot.accounts:
            previous_close = account.equity_curve[-1].equity
            self.assertAlmostEqual(
                account.today_return_pct,
                (account.equity / previous_close - 1.0) * 100.0,
                places=6,
            )
            self.assertAlmostEqual(
                account.today_profit_cny, account.equity - previous_close, places=6
            )


if __name__ == "__main__":
    unittest.main()
