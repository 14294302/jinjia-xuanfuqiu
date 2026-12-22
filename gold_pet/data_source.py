from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from .models import Bar, DailyBar, Quote

SINA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Referer": "https://finance.sina.com.cn",
}
EASTMONEY_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Referer": "https://quote.eastmoney.com/",
}
SPOT_SOURCE = "sina_xau_cny"
SPOT_DEFAULT_NAME = "伦敦金现折算"
JD_SOURCE = "jd_zheshang"
JD_QUOTE_URL = "https://api.jdjygold.com/gw2/generic/produTools/h5/m/getGoldPrice"
JD_KLINE_URL = "https://api.jdjygold.com/gw2/generic/hj/h5/m/getKlineAndIndicators"
JD_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Referer": "https://m.jdjygold.com/",
    "Origin": "https://m.jdjygold.com",
}
_SPOT_ASSIGNMENT = re.compile(r'var\s+hq_str_([A-Za-z0-9_]+)\s*=\s*"([^"]*)"')


class GoldDataError(RuntimeError):
    pass


def parse_quote_fields(
    fields: list[str], *, symbol: str, fetched_at: datetime, source: str = "sina"
) -> Quote:
    if len(fields) < 18:
        raise GoldDataError("新浪行情字段不足")
    name = fields[0].strip() or "沪金主连"
    try:
        price = float(fields[8] or fields[6] or fields[7])
        open_ = float(fields[2] or 0)
        high = float(fields[3] or 0)
        low = float(fields[4] or 0)
        prev_settlement = float(fields[10] or 0)
        bid = float(fields[6] or 0)
        ask = float(fields[7] or 0)
        open_interest = float(fields[13] or 0)
        volume = float(fields[14] or 0)
    except (TypeError, ValueError) as exc:
        raise GoldDataError(f"新浪行情数值解析失败: {exc}") from exc
    if price <= 0:
        raise GoldDataError("新浪行情价格为空")
    quote_date = fields[17].strip()
    clock = fields[1].strip().zfill(6)
    try:
        quote_time = datetime.strptime(
            f"{quote_date} {clock}", "%Y-%m-%d %H%M%S"
        )
    except ValueError:
        quote_time = fetched_at
    # 夜盘行情的日期字段可能是交易日而非自然日，按当前时间纠偏。
    if quote_time > fetched_at + timedelta(minutes=10):
        quote_time -= timedelta(days=1)
    elif quote_time < fetched_at - timedelta(hours=15):
        quote_time += timedelta(days=1)
    return Quote(
        name=name,
        price=price,
        open=open_,
        high=high,
        low=low,
        prev_settlement=prev_settlement,
        bid=bid,
        ask=ask,
        volume=volume,
        open_interest=open_interest,
        quote_time=quote_time,
        source=source,
        fetched_at=fetched_at,
    )


def parse_quote_text(text: str, *, symbol: str, now: datetime) -> Quote:
    match = re.search(r'="([^"]*)"', text)
    if not match or not match.group(1).strip():
        raise GoldDataError("新浪行情返回为空")
    fields = match.group(1).split(",")
    return parse_quote_fields(fields, symbol=symbol, fetched_at=now)


def parse_spot_quote_text(
    text: str,
    *,
    now: datetime,
    name: str = SPOT_DEFAULT_NAME,
    spot_code: str = "hf_XAU",
    fx_code: str = "USDCNY",
    conversion: float = 0.03215,
) -> Quote:
    """解析新浪外盘行情并折算为人民币元/克。

    hf_XAU 字段顺序：最新价、昨收、买价、卖价、最高、最低、时间、
    昨结算、今开、持仓、空、空、日期、名称、人民币报价。
    USDCNY 的当前价为名称字段前的最后一项；这里用倒数第三项，兼容
    两种新浪汇率返回格式。
    """
    assignments = {
        code.upper(): data.split(",")
        for code, data in _SPOT_ASSIGNMENT.findall(text)
    }
    spot_fields = assignments.get(spot_code.upper())
    fx_fields = assignments.get(fx_code.upper())
    if not spot_fields or len(spot_fields) < 14:
        raise GoldDataError("新浪伦敦金行情字段不足")
    if not fx_fields or len(fx_fields) < 10:
        raise GoldDataError("新浪美元人民币汇率字段不足")

    def number(fields: list[str], index: int, *, fallback: float = 0.0) -> float:
        with_value = (fields[index] or "").strip() if index < len(fields) else ""
        try:
            return float(with_value) if with_value else fallback
        except ValueError as exc:
            raise GoldDataError(f"新浪外盘行情数值解析失败: {with_value}") from exc

    raw_price = number(spot_fields, 0) or number(spot_fields, 2) or number(spot_fields, 3)
    if raw_price <= 0:
        raise GoldDataError("新浪伦敦金价格为空")
    raw_high = number(spot_fields, 4, fallback=raw_price)
    raw_low = number(spot_fields, 5, fallback=raw_price)
    raw_prev = number(spot_fields, 7)
    raw_open = number(spot_fields, 8)
    raw_bid = number(spot_fields, 2)
    raw_ask = number(spot_fields, 3)

    fx_price = number(fx_fields, 8) or number(fx_fields, 1)
    if fx_price <= 1 or fx_price >= 20:
        raise GoldDataError("新浪美元人民币汇率异常")

    quote_date = (spot_fields[12] or "").strip()
    clock = (spot_fields[6] or "").strip().zfill(8)
    try:
        quote_time = datetime.strptime(
            f"{quote_date} {clock}", "%Y-%m-%d %H:%M:%S"
        )
    except ValueError:
        quote_time = now
    if quote_time > now + timedelta(minutes=10):
        quote_time -= timedelta(days=1)

    multiplier = float(conversion) * fx_price
    return Quote(
        name=name or SPOT_DEFAULT_NAME,
        price=raw_price * multiplier,
        open=raw_open * multiplier,
        high=max(raw_high, raw_price) * multiplier,
        low=min(raw_low, raw_price) * multiplier if raw_low > 0 else raw_price * multiplier,
        prev_settlement=raw_prev * multiplier if raw_prev > 0 else raw_price * multiplier,
        bid=raw_bid * multiplier,
        ask=raw_ask * multiplier,
        volume=0.0,
        open_interest=0.0,
        quote_time=quote_time,
        source=SPOT_SOURCE,
        fetched_at=now,
    )


def _jd_number(value: Any, *, fallback: float = 0.0) -> float:
    if value is None or value == "":
        return fallback
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise GoldDataError(f"京东浙商金价数值解析失败: {value!r}") from exc


def _jd_datetime(value: Any, *, now: datetime) -> datetime:
    if isinstance(value, dict):
        try:
            return datetime(
                int(value["year"]),
                int(value["monthValue"]),
                int(value["dayOfMonth"]),
                int(value["hour"]),
                int(value["minute"]),
                int(value["second"]),
            )
        except (KeyError, TypeError, ValueError):
            return now
    if isinstance(value, str) and value.strip():
        try:
            return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).replace(
                tzinfo=None
            )
        except ValueError:
            return now
    return now


def parse_zheshang_quote_payload(
    payload: dict[str, Any], *, now: datetime, fallback_name: str = "浙商银行积存金"
) -> Quote:
    """解析京东金融公开的浙商银行积存金实时报价（24 小时口径）。"""
    if payload.get("resultCode") not in (0, "0"):
        raise GoldDataError(str(payload.get("resultMsg") or "浙商积存金报价返回异常"))
    result = payload.get("resultData")
    if not isinstance(result, dict) or result.get("code") not in ("0000", "00000000"):
        raise GoldDataError(str((result or {}).get("resultMsg") or "浙商积存金报价返回为空"))
    data = result.get("data")
    if not isinstance(data, dict):
        raise GoldDataError("浙商积存金报价数据为空")
    price = _jd_number(data.get("lastPrice"))
    if price <= 0:
        raise GoldDataError("浙商积存金价格为空")
    high = _jd_number(data.get("highPrice"), fallback=price)
    low = _jd_number(data.get("lowPrice"), fallback=price)
    previous = _jd_number(data.get("preClose"), fallback=price)
    quote_time = _jd_datetime(data.get("tradeDateTime"), now=now)
    if quote_time > now + timedelta(minutes=10):
        quote_time -= timedelta(days=1)
    return Quote(
        name=str(data.get("name") or fallback_name),
        price=price,
        open=_jd_number(data.get("openPrice")),
        high=max(high, price),
        low=min(low, price) if low > 0 else price,
        prev_settlement=previous if previous > 0 else price,
        bid=0.0,
        ask=0.0,
        volume=_jd_number(data.get("tradeVol")),
        open_interest=0.0,
        quote_time=quote_time,
        source=JD_SOURCE,
        fetched_at=now,
    )


def parse_zheshang_kline_payload(
    payload: dict[str, Any],
    *,
    now: datetime,
    daily: bool = False,
    cutoff_seconds: int = 30,
) -> list[Bar] | list[DailyBar]:
    """解析京东金融浙商积存金 5 分钟/日线 OHLC。"""
    if payload.get("resultCode") not in (0, "0"):
        raise GoldDataError(str(payload.get("resultMsg") or "浙商积存金K线返回异常"))
    result = payload.get("resultData")
    if not isinstance(result, dict) or result.get("code") not in ("0000", "00000000"):
        raise GoldDataError(str((result or {}).get("resultMsg") or "浙商积存金K线返回为空"))
    data = result.get("data")
    dots = data.get("dots") if isinstance(data, dict) else None
    if not isinstance(dots, list):
        raise GoldDataError("浙商积存金K线格式异常")
    cutoff = now - timedelta(seconds=cutoff_seconds)
    rows: dict[datetime, Bar | DailyBar] = {}
    for dot in dots:
        if not isinstance(dot, dict):
            continue
        try:
            ts = datetime.fromisoformat(str(dot["tradeDateTime"]).replace("Z", "+00:00")).replace(
                tzinfo=None
            )
        except (KeyError, TypeError, ValueError):
            continue
        if ts > now:
            continue
        if not daily and ts > cutoff:
            continue
        open_ = _jd_number(dot.get("openPrice"))
        high = _jd_number(dot.get("highPrice"))
        low = _jd_number(dot.get("lowPrice"))
        close = _jd_number(dot.get("closePrice"))
        if min(open_, high, low, close) <= 0:
            continue
        if daily:
            ts = ts.replace(hour=0, minute=0, second=0, microsecond=0)
            rows[ts] = DailyBar(
                ts=ts,
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=_jd_number(dot.get("tradeVol")),
                open_interest=0.0,
                settlement=_jd_number(dot.get("preClose")),
            )
        else:
            rows[ts] = Bar(
                ts=ts,
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=_jd_number(dot.get("tradeVol")),
                open_interest=0.0,
            )
    return [rows[key] for key in sorted(rows)]


def parse_bar_payload(payload: list[dict[str, Any]], *, now: datetime) -> list[Bar]:
    """只保留已经收盘的K线。接口把当前未收盘K线也按收盘时刻标在末尾。"""
    cutoff = now - timedelta(seconds=30)
    bars: dict[datetime, Bar] = {}
    for row in payload:
        try:
            ts = datetime.strptime(str(row["d"]), "%Y-%m-%d %H:%M:%S")
            bar = Bar(
                ts=ts,
                open=float(row["o"]),
                high=float(row["h"]),
                low=float(row["l"]),
                close=float(row["c"]),
                volume=float(row.get("v") or 0),
                open_interest=float(row.get("p") or 0),
            )
        except (KeyError, TypeError, ValueError):
            continue
        if bar.close <= 0 or bar.high <= 0 or bar.low <= 0:
            continue
        bars[ts] = bar
    ordered = [bars[key] for key in sorted(bars)]
    # 当前未收盘K线不进入策略和净值，避免未来函数。
    return [bar for bar in ordered if bar.ts <= cutoff]


def parse_daily_payload(
    payload: list[dict[str, Any]], *, keep_rows: int = 120
) -> list[DailyBar]:
    rows: dict[datetime, DailyBar] = {}
    for row in payload:
        try:
            ts = datetime.strptime(str(row["d"])[:10], "%Y-%m-%d")
            bar = DailyBar(
                ts=ts,
                open=float(row["o"]),
                high=float(row["h"]),
                low=float(row["l"]),
                close=float(row["c"]),
                volume=float(row.get("v") or 0),
                open_interest=float(row.get("p") or 0),
                settlement=float(row.get("s") or 0),
            )
        except (KeyError, TypeError, ValueError):
            continue
        if bar.close <= 0:
            continue
        rows[ts] = bar
    ordered = [rows[key] for key in sorted(rows)]
    return ordered[-keep_rows:]


class GoldDataSource:
    """新浪期货行情主源，东方财富实时报价回退，本地 JSON 缓存兜底。"""

    def __init__(
        self,
        cache_dir: Path,
        symbol: str = "AU0",
        quote_code: str = "nf_AU0",
        *,
        quote_mode: str = "au0",
        spot_code: str = "hf_XAU",
        fx_code: str = "USDCNY",
        spot_name: str = SPOT_DEFAULT_NAME,
        conversion: float = 0.03215,
        product_sku: str = "1961543816",
        gold_code: str = "CZB-JCJ",
    ):
        if quote_mode not in ("au0", "xau_cny", "jd_zheshang"):
            raise ValueError(f"不支持的实时报价模式: {quote_mode}")
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.symbol = symbol
        self.quote_code = quote_code
        self.quote_mode = quote_mode
        self.spot_code = spot_code
        self.fx_code = fx_code
        self.spot_name = spot_name
        self.conversion = conversion
        self.product_sku = str(product_sku)
        self.gold_code = gold_code
        self._bars_history_loaded = False
        self._daily_history_loaded = False
        self.session = requests.Session()

    # ---------- network ----------
    def _get(self, url: str, *, headers: dict[str, str], timeout: tuple[float, float] = (5, 15)) -> requests.Response:
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                response = self.session.get(url, headers=headers, timeout=timeout)
                response.raise_for_status()
                return response
            except requests.RequestException as exc:  # noqa: PERF203
                last_error = exc
                if attempt == 0:
                    continue
        raise GoldDataError(f"网络请求失败: {last_error}")

    def _post_json(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        headers: dict[str, str],
        timeout: tuple[float, float] = (5, 15),
    ) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                response = self.session.post(
                    url, json=payload, headers=headers, timeout=timeout
                )
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict):
                    raise GoldDataError("行情接口返回非JSON对象")
                return data
            except (requests.RequestException, ValueError) as exc:  # noqa: PERF203
                last_error = exc
                if attempt == 0:
                    continue
        raise GoldDataError(f"网络请求失败: {last_error}")

    def _fetch_zheshang_quote(self, *, now: datetime) -> Quote:
        url = f"{JD_QUOTE_URL}?goldCode={self.gold_code}"
        response = self._get(url, headers=JD_HEADERS, timeout=(4, 8))
        try:
            payload = response.json()
        except ValueError as exc:
            raise GoldDataError(f"浙商积存金报价JSON解析失败: {exc}") from exc
        return parse_zheshang_quote_payload(payload, now=now)

    def _fetch_zheshang_kline(
        self, *, now: datetime, daily: bool
    ) -> list[Bar] | list[DailyBar]:
        history_flag = self._daily_history_loaded if daily else self._bars_history_loaded
        limit = 1000 if daily else 3000
        if history_flag:
            limit = 60 if daily else 300
        payload = self._post_json(
            JD_KLINE_URL,
            {
                "productSku": self.product_sku,
                "kType": "day" if daily else "m5",
                "withHistory": True,
                "barCount": limit,
                "indicators": [],
            },
            headers=JD_HEADERS,
            timeout=(5, 20),
        )
        rows = parse_zheshang_kline_payload(payload, now=now, daily=daily)
        if not rows:
            raise GoldDataError("浙商积存金K线为空")
        if daily:
            self._daily_history_loaded = True
        else:
            self._bars_history_loaded = True
        return rows

    def fetch_quote(self) -> Quote:
        now = datetime.now()
        if self.quote_mode == "jd_zheshang":
            return self._fetch_zheshang_quote(now=now)
        if self.quote_mode == "xau_cny":
            return self._fetch_spot_quote(now=now)
        errors: list[str] = []
        try:
            url = f"https://hq.sinajs.cn/list={self.quote_code}"
            response = self._get(url, headers=SINA_HEADERS, timeout=(4, 8))
            text = response.content.decode("gb18030", errors="replace")
            return parse_quote_text(text, symbol=self.symbol, now=now)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"新浪: {exc}")
        try:
            quote = self._fetch_eastmoney_quote(now=now)
            return quote
        except Exception as exc:  # noqa: BLE001
            errors.append(f"东方财富: {exc}")
        raise GoldDataError("；".join(errors))

    def _fetch_spot_quote(self, *, now: datetime) -> Quote:
        url = f"https://hq.sinajs.cn/list={self.spot_code},{self.fx_code}"
        response = self._get(url, headers=SINA_HEADERS, timeout=(4, 8))
        text = response.content.decode("gb18030", errors="replace")
        return parse_spot_quote_text(
            text,
            now=now,
            name=self.spot_name,
            spot_code=self.spot_code,
            fx_code=self.fx_code,
            conversion=self.conversion,
        )

    def _fetch_eastmoney_quote(self, *, now: datetime) -> Quote:
        url = (
            "https://push2.eastmoney.com/api/qt/stock/get?"
            "secid=113.aum&fields=f43,f44,f45,f46,f47,f48,f57,f58,f59,f60,f86"
        )
        response = self._get(url, headers=EASTMONEY_HEADERS, timeout=(4, 8))
        payload = response.json()
        data = payload.get("data")
        if not isinstance(data, dict) or data.get("f43") in (None, "-"):
            raise GoldDataError("东方财富返回为空")
        scale = float(10 ** int(data.get("f59") or 2))
        price = float(data["f43"]) / scale
        if price <= 0:
            raise GoldDataError("东方财富价格为空")
        stamp = data.get("f86")
        if stamp:
            quote_time = datetime.fromtimestamp(int(stamp))
        else:
            quote_time = now
        if quote_time > now + timedelta(minutes=10):
            quote_time -= timedelta(days=1)
        return Quote(
            name=str(data.get("f58") or "沪金主连"),
            price=price,
            open=float(data.get("f46") or 0) / scale,
            high=float(data.get("f44") or 0) / scale,
            low=float(data.get("f45") or 0) / scale,
            prev_settlement=float(data.get("f60") or 0) / scale,
            bid=0.0,
            ask=0.0,
            volume=float(data.get("f47") or 0),
            open_interest=0.0,
            quote_time=quote_time,
            source="eastmoney",
            fetched_at=now,
        )

    def fetch_bars(self, interval: int = 5) -> list[Bar]:
        now = datetime.now()
        if self.quote_mode == "jd_zheshang":
            return self._fetch_zheshang_kline(now=now, daily=False)  # type: ignore[return-value]
        url = (
            "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
            "var%20t=/InnerFuturesNewService.getFewMinLine?"
            f"symbol={self.symbol}&type={interval}"
        )
        response = self._get(url, headers=SINA_HEADERS, timeout=(5, 20))
        text = response.content.decode("gb18030", errors="replace")
        match = re.search(r"var\s+t\s*=\s*\((.*)\)\s*;?", text, re.S)
        if not match:
            raise GoldDataError("新浪K线返回格式异常")
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise GoldDataError(f"新浪K线JSON解析失败: {exc}") from exc
        bars = parse_bar_payload(payload, now=now)
        if not bars:
            raise GoldDataError("新浪K线为空")
        return bars

    def fetch_daily(self) -> list[DailyBar]:
        if self.quote_mode == "jd_zheshang":
            return self._fetch_zheshang_kline(now=datetime.now(), daily=True)  # type: ignore[return-value]
        url = (
            "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
            "var%20t=/InnerFuturesNewService.getDailyKLine?"
            f"symbol={self.symbol}"
        )
        response = self._get(url, headers=SINA_HEADERS, timeout=(5, 20))
        text = response.content.decode("gb18030", errors="replace")
        match = re.search(r"var\s+t\s*=\s*\((.*)\)\s*;?", text, re.S)
        if not match:
            raise GoldDataError("新浪日线返回格式异常")
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise GoldDataError(f"新浪日线JSON解析失败: {exc}") from exc
        rows = parse_daily_payload(payload)
        if not rows:
            raise GoldDataError("新浪日线为空")
        return rows

    # ---------- cache ----------
    def _cache_path(self, kind: str) -> Path:
        return self.cache_dir / f"{kind}_{self.symbol}.json"

    def _write_cache(self, kind: str, data: Any) -> None:
        path = self._cache_path(kind)
        tmp = path.with_suffix(".tmp")
        payload = {
            "fetched_at": datetime.now().isoformat(),
            "source": "jd_zheshang" if self.quote_mode == "jd_zheshang" else "sina",
            "data": data,
        }
        try:
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            os.replace(tmp, path)
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def _read_cache(self, kind: str) -> tuple[Any, datetime, str] | None:
        path = self._cache_path(kind)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            data = payload["data"]
            fetched_at = datetime.fromisoformat(payload["fetched_at"])
            source = str(payload.get("source", "sina"))
            return data, fetched_at, source
        except (OSError, ValueError, KeyError, TypeError):
            return None

    # quote
    def save_quote_cache(self, quote: Quote) -> None:
        self._write_cache("quote", quote.to_dict())

    def load_quote_cache(self) -> tuple[Quote, datetime] | None:
        cached = self._read_cache("quote")
        if not cached:
            return None
        data, fetched_at, _ = cached
        try:
            quote = Quote.from_dict(data)
        except (KeyError, TypeError, ValueError):
            return None
        return quote, fetched_at

    # bars
    def save_bars_cache(self, bars: list[Bar], interval: int = 5) -> None:
        self._write_cache(f"bars{interval}", [bar.to_dict() for bar in bars])

    def load_bars_cache(self, interval: int = 5) -> tuple[list[Bar], datetime] | None:
        cached = self._read_cache(f"bars{interval}")
        if not cached:
            return None
        data, fetched_at, _ = cached
        try:
            bars = sorted((Bar.from_dict(row) for row in data), key=lambda bar: bar.ts)
        except (KeyError, TypeError, ValueError):
            return None
        return bars, fetched_at

    # daily
    def save_daily_cache(self, bars: list[DailyBar]) -> None:
        self._write_cache("daily", [bar.to_dict() for bar in bars])

    def load_daily_cache(self) -> tuple[list[DailyBar], datetime] | None:
        cached = self._read_cache("daily")
        if not cached:
            return None
        data, fetched_at, _ = cached
        try:
            bars = sorted((DailyBar.from_dict(row) for row in data), key=lambda bar: bar.ts)
        except (KeyError, TypeError, ValueError):
            return None
        return bars, fetched_at


def data_source_from_config(config: dict[str, Any], cache_path: Path) -> GoldDataSource:
    """按 config.json 构造行情源，控制器、重建工具和探测脚本共用。"""
    return GoldDataSource(
        cache_path,
        symbol=str(config.get("symbol", "AU0")),
        quote_code=str(config.get("quote_code", "nf_AU0")),
        quote_mode=str(config.get("realtime_source", "au0")),
        spot_code=str(config.get("spot_quote_code", "hf_XAU")),
        fx_code=str(config.get("fx_quote_code", "USDCNY")),
        spot_name=str(config.get("spot_display_name", SPOT_DEFAULT_NAME)),
        conversion=float(config.get("xau_cny_conversion", 0.03215)),
        product_sku=str(config.get("product_sku", "1961543816")),
        gold_code=str(config.get("gold_code", "CZB-JCJ")),
    )
