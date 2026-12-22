from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import BAR_MINUTES, cache_dir, intraday_dir, masters_dir
from .data_source import GoldDataSource
from .engine import EngineError, TradingEngine
from .intraday import IntradayRecorder
from .masters import Inception, MasterMemory
from .models import Bar, DailyBar, Quote
from .state import AppSnapshot, make_snapshot

log = logging.getLogger(__name__)


class GoldPetController:
    """后台线程：加载可用的5分钟K线、轮询实时报价、更新模拟账户。"""

    def __init__(self, config: dict[str, Any], *, data_source: GoldDataSource | None = None):
        self.config = config
        self.data_source = data_source or GoldDataSource(
            cache_dir(),
            symbol=config["symbol"],
            quote_code=config["quote_code"],
            quote_mode=str(config.get("realtime_source", "au0")),
            spot_code=str(config.get("spot_quote_code", "hf_XAU")),
            fx_code=str(config.get("fx_quote_code", "USDCNY")),
            spot_name=str(config.get("spot_display_name", "伦敦金现折算")),
            conversion=float(config.get("xau_cny_conversion", 0.03215)),
        )
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._engine: TradingEngine | None = None
        self._quote: Quote | None = None
        self._bars: list[Bar] = []
        self._daily: list[DailyBar] = []
        self._intraday = IntradayRecorder(
            intraday_dir(), symbol=str(config["symbol"]), sample_seconds=10.0
        )
        self._memory = MasterMemory(masters_dir())
        self._inception: Inception | None = self._memory.load_inception()
        self._loading = True
        self._mode = "loading"  # loading / cache / live
        self._errors: dict[str, str] = {}
        self._version = 0
        self._quote_seq = 0
        self._snapshot = make_snapshot(
            engine=None,
            quote=None,
            config=config,
            now=datetime.now(),
            loading=True,
            error=None,
            data_note="正在加载",
            version=0,
            quote_seq=0,
        )
        self._last_cached_bar_ts: datetime | None = None
        self._last_cached_bar_count = 0
        self._last_cached_daily_day = None
        self._last_cached_daily_count = 0
        self._last_quote_cache: float = 0.0
        self._last_publish: float = 0.0

    # ---------- public ----------
    @property
    def snapshot(self) -> AppSnapshot:
        with self._lock:
            return self._snapshot

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="gold-pet-data", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    # ---------- worker ----------
    def _run(self) -> None:
        try:
            self._load_cache_first()
            ok = self._initial_network_load()
            next_quote = time.monotonic() + (
                float(self.config["poll_quote_sec"]) if ok else 4.0
            )
            next_bars = time.monotonic() + (
                float(self.config["poll_bars_sec"]) if ok else 4.0
            )
            next_daily = time.monotonic() + (
                float(self.config["poll_daily_sec"]) if ok else 4.0
            )
            while not self._stop.is_set():
                now_mono = time.monotonic()
                if self._engine is None:
                    # 没有可用历史数据或缓存时，重试完整加载
                    if now_mono >= next_quote:
                        ok = self._initial_network_load()
                        if ok:
                            next_quote = now_mono + float(self.config["poll_quote_sec"])
                            next_bars = now_mono + float(self.config["poll_bars_sec"])
                            next_daily = now_mono + float(self.config["poll_daily_sec"])
                        else:
                            next_quote = now_mono + 4.0
                    self._maybe_publish()
                    self._stop.wait(0.2)
                    continue

                if now_mono >= next_quote:
                    self._poll_quote()
                    next_quote = now_mono + float(self.config["poll_quote_sec"])
                if now_mono >= next_bars:
                    self._poll_bars()
                    next_bars = now_mono + float(self.config["poll_bars_sec"])
                if now_mono >= next_daily:
                    self._poll_daily()
                    next_daily = now_mono + float(self.config["poll_daily_sec"])
                self._maybe_publish()
                self._stop.wait(0.15)
        except Exception:  # noqa: BLE001
            log.exception("数据线程异常退出")
            self._set_error("worker", "后台数据线程异常，请重启程序")
            self._publish(now=datetime.now())
        finally:
            self._publish(now=datetime.now())

    def _load_cache_first(self) -> None:
        try:
            bars_cache = self.data_source.load_bars_cache(BAR_MINUTES)
            daily_cache = self.data_source.load_daily_cache()
            quote_cache = self.data_source.load_quote_cache()
        except Exception as exc:  # noqa: BLE001
            log.warning("读取缓存失败: %s", exc)
            return
        if quote_cache and quote_cache[0].price > 0:
            self._quote = quote_cache[0]
        if not bars_cache:
            return
        bars = bars_cache[0]
        daily = daily_cache[0] if daily_cache else []
        if not bars:
            return
        self._bars = bars
        self._daily = daily
        self._last_cached_bar_ts = bars[-1].ts
        self._last_cached_bar_count = len(bars)
        if daily:
            self._last_cached_daily_day = daily[-1].day
            self._last_cached_daily_count = len(daily)
        if self._inception is None:
            log.info("大师记忆尚未建立，等待首轮实时行情后从当前开始")
            return
        try:
            self._engine = self._build_engine(daily=daily)
        except Exception as exc:  # noqa: BLE001
            log.warning("缓存历史无法恢复大师账本: %s", exc)
            self._engine = None
            return
        self._version += 1
        self._loading = False
        self._mode = "cache"
        self._sync_memory(self._engine, saved_at=datetime.now())
        cache_age = bars_cache[1].strftime("%m-%d %H:%M")
        log.info(
            "使用缓存恢复大师记忆：%s 根K线，记忆起点 %s，截至 %s",
            len(bars),
            self._inception.ts.strftime("%Y-%m-%d %H:%M:%S"),
            cache_age,
        )
        self._publish(now=datetime.now())

    def _build_engine(self, *, daily: list[DailyBar] | None = None) -> TradingEngine:
        if self._inception is None:
            raise EngineError("大师记忆起点尚未建立")
        return TradingEngine(
            config=self.config,
            bars=self._bars,
            daily=self._daily if daily is None else daily,
            now=datetime.now(),
            inception_ts=self._inception.ts,
            inception_price=self._inception.price,
        )

    def _sync_memory(self, engine: TradingEngine, *, saved_at: datetime | None = None) -> None:
        try:
            self._memory.sync(engine, saved_at=saved_at)
        except Exception as exc:  # noqa: BLE001
            log.warning("大师记忆写入失败: %s", exc)

    @staticmethod
    def _merge_bars(existing: list[Bar], incoming: list[Bar]) -> list[Bar]:
        by_ts = {bar.ts: bar for bar in existing}
        by_ts.update({bar.ts: bar for bar in incoming})
        return sorted(by_ts.values(), key=lambda bar: bar.ts)

    @staticmethod
    def _merge_daily(existing: list[DailyBar], incoming: list[DailyBar]) -> list[DailyBar]:
        by_day = {bar.day: bar for bar in existing}
        by_day.update({bar.day: bar for bar in incoming})
        return [by_day[key] for key in sorted(by_day)]

    def _initial_network_load(self) -> bool:
        errors: dict[str, str] = {}
        quote: Quote | None = None
        bars: list[Bar] | None = None
        daily: list[DailyBar] | None = None
        try:
            quote = self.data_source.fetch_quote()
        except Exception as exc:  # noqa: BLE001
            errors["quote"] = f"报价: {exc}"
        try:
            bars = self.data_source.fetch_bars(BAR_MINUTES)
        except Exception as exc:  # noqa: BLE001
            errors["bars"] = f"K线: {exc}"
        try:
            daily = self.data_source.fetch_daily()
        except Exception as exc:  # noqa: BLE001
            errors["daily"] = f"日线: {exc}"

        if quote is not None:
            self._quote = quote
            self._quote_seq += 1
            self._save_quote_cache(quote, force=True)
        if bars is not None:
            self._bars = self._merge_bars(self._bars, bars)
            self._save_bars_cache(self._bars, force=True)
        if daily is not None:
            self._daily = self._merge_daily(self._daily, daily)
            self._save_daily_cache(self._daily, force=True)

        if self._inception is None and self._bars:
            price = (
                quote.price
                if quote is not None and quote.price > 0
                else self._quote.price
                if self._quote is not None and self._quote.price > 0
                else self._bars[-1].close
            )
            self._inception = self._memory.bootstrap(
                ts=datetime.now(),
                price=price,
                config=self.config,
            )
            log.info(
                "五位投资大师记忆起点：%s，起点价 %.2f，初始权益 %.2f 元",
                self._inception.ts.isoformat(),
                self._inception.price,
                (float(self.config.get("initial_cash_g", 5.0)) + float(self.config.get("initial_position_g", 0.0)))
                * self._inception.price,
            )

        if self._bars and self._inception is not None:
            try:
                engine = self._build_engine()
                self._engine = engine
                self._version += 1
                self._sync_memory(engine)
            except Exception as exc:  # noqa: BLE001
                errors["engine"] = f"账本: {exc}"

        self._errors = errors
        if self._engine is not None and not errors:
            self._loading = False
            self._mode = "live"
            log.info(
                "行情加载完成：%s 根5分钟K线，日线 %s 根，最新交易日 %s",
                len(self._bars),
                len(self._daily),
                self._bars[-1].ts,
            )
            self._publish(now=datetime.now())
            return True
        if self._engine is not None:
            self._loading = False
            if quote is not None or bars is not None or daily is not None:
                self._mode = "live"
            elif self._mode not in ("cache", "live"):
                self._mode = "offline"
            log.warning("行情部分失败，使用已有数据继续: %s", errors)
            self._publish(now=datetime.now())
            return False
        self._loading = False
        self._mode = "offline" if self._engine is None else self._mode
        log.warning("首轮行情加载失败: %s", errors)
        self._publish(now=datetime.now())
        return False

    def _poll_quote(self) -> None:
        try:
            quote = self.data_source.fetch_quote()
        except Exception as exc:  # noqa: BLE001
            self._set_error("quote", f"实时报价获取失败: {exc}")
            return
        changed = False
        if self._quote is None:
            changed = True
        else:
            changed = (
                abs(quote.price - self._quote.price) > 1e-9
                or quote.quote_time != self._quote.quote_time
            )
        self._quote = quote
        self._clear_error("quote")
        if changed:
            self._quote_seq += 1
        if self._mode in ("cache", "offline"):
            self._mode = "live"
        self._save_quote_cache(quote)

    def _poll_bars(self) -> None:
        try:
            bars = self.data_source.fetch_bars(BAR_MINUTES)
        except Exception as exc:  # noqa: BLE001
            self._set_error("bars", f"5分钟K线更新失败: {exc}")
            return
        self._clear_error("bars")
        if self._engine is None:
            return
        update = self._engine.append_bars(bars)
        if update.new_bars:
            self._version += 1
            self._bars = self._engine.bars
            self._save_bars_cache(self._bars)
            self._sync_memory(self._engine)
            if update.new_trades:
                log.info(
                    "新K线 %s 根，新增成交 %s 笔",
                    update.new_bars,
                    update.new_trades,
                )
            else:
                log.info("新K线 %s 根，无新增成交", update.new_bars)

    def _poll_daily(self) -> None:
        try:
            daily = self.data_source.fetch_daily()
        except Exception as exc:  # noqa: BLE001
            self._set_error("daily", f"日线更新失败: {exc}")
            return
        self._clear_error("daily")
        self._daily = self._merge_daily(self._daily, daily)
        self._save_daily_cache(self._daily)
        if self._engine is not None:
            self._engine.update_daily(self._daily)

    def _set_error(self, key: str, message: str) -> None:
        previous = self._errors.get(key)
        self._errors[key] = message
        if previous != message:
            log.warning("%s", message)
        if self._mode == "live":
            self._publish(now=datetime.now())

    def _clear_error(self, key: str) -> None:
        if key in self._errors:
            self._errors.pop(key, None)

    def _save_quote_cache(self, quote: Quote, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_quote_cache < 20.0:
            return
        try:
            self.data_source.save_quote_cache(quote)
            self._last_quote_cache = now
        except OSError as exc:
            log.debug("报价缓存写入失败: %s", exc)

    def _save_bars_cache(self, bars: list[Bar], *, force: bool = False) -> None:
        if not bars:
            return
        last = bars[-1].ts
        if not force and self._last_cached_bar_ts == last and self._last_cached_bar_count == len(bars):
            return
        try:
            self.data_source.save_bars_cache(bars, BAR_MINUTES)
            self._last_cached_bar_ts = last
            self._last_cached_bar_count = len(bars)
        except OSError as exc:
            log.debug("K线缓存写入失败: %s", exc)

    def _save_daily_cache(self, daily: list[DailyBar], *, force: bool = False) -> None:
        if not daily:
            return
        last = daily[-1].day
        if not force and self._last_cached_daily_day == last and self._last_cached_daily_count == len(daily):
            return
        try:
            self.data_source.save_daily_cache(daily)
            self._last_cached_daily_day = last
            self._last_cached_daily_count = len(daily)
        except OSError as exc:
            log.debug("日线缓存写入失败: %s", exc)

    # ---------- snapshot ----------
    def _data_note(self) -> str:
        if self._engine is None:
            if self._loading:
                return "正在加载5分钟行情"
            return "数据源暂不可用，稍后重试"
        if self._mode == "loading":
            return "正在加载5分钟行情"
        if self._mode == "cache":
            return "缓存数据 · 等待实时更新"
        if self._errors:
            return "实时 · 部分数据延迟"
        if self._quote is not None and self._quote.source == "sina_xau_cny":
            return "24h · 伦敦金现折算 · 新浪财经"
        return "实时 · 新浪财经/东方财富"

    def _combined_error(self) -> str | None:
        if not self._errors:
            return None
        priority = ("quote", "bars", "daily", "engine", "worker")
        messages = [self._errors[key] for key in priority if key in self._errors]
        for key, value in self._errors.items():
            if key not in priority:
                messages.append(value)
        if not messages:
            return None
        text = "；".join(messages)
        return text if len(text) <= 220 else text[:217] + "..."

    def _record_intraday(self) -> None:
        try:
            # 沪金 5 分钟K线与 24h 折算价是两个口径，不能混进同一条当日曲线。
            bar_backfill = (
                [] if self.config.get("realtime_source") == "xau_cny" else self._bars
            )
            self._intraday.update(
                now=datetime.now(),
                quote=self._quote,
                bars=bar_backfill,
            )
        except Exception:  # noqa: BLE001
            log.exception("今日金价采样异常")

    def _maybe_publish(self) -> None:
        self._record_intraday()
        now_mono = time.monotonic()
        if now_mono - self._last_publish >= 1.0:
            self._publish(now=datetime.now())

    def _publish(self, *, now: datetime) -> None:
        with self._lock:
            self._record_intraday()
            engine = self._engine
            quote = self._quote
            loading = self._loading
            version = self._version
            quote_seq = self._quote_seq
            intraday_points = self._intraday.points
            intraday_seq = self._intraday.version
            error = self._combined_error()
            if engine is None and not loading and error is None:
                error = "尚未取得可用的历史行情"
            snapshot = make_snapshot(
                engine=engine,
                quote=quote,
                config=self.config,
                now=now,
                loading=loading,
                error=error,
                data_note=self._data_note(),
                version=version,
                quote_seq=quote_seq,
                intraday_points=intraday_points,
                intraday_seq=intraday_seq,
            )
            self._snapshot = snapshot
            self._last_publish = time.monotonic()
