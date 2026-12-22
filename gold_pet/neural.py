"""日线神经网络的离线特征与纯 Python 推理。

训练脚本使用 torch 训练并导出权重；应用运行时只读取 JSON 权重，
不依赖 torch。网络输入只用目标交易日之前已经收完的日线，以及当天
已知的开盘价，避免未来函数。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .models import Bar, DailyBar

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "neural_daily.json"
MIN_HISTORY = 60

FEATURE_NAMES: tuple[str, ...] = (
    "ret1",
    "ret3",
    "ret5",
    "ret10",
    "ret20",
    "ema20_dist",
    "ema50_dist",
    "rsi14_norm",
    "macd_hist_norm",
    "atr14_pct",
    "bb_position",
    "vol5",
    "vol20",
    "range20",
    "prev_gap",
    "prev_intraday",
    "today_gap",
    "dow_sin",
    "dow_cos",
)


def _ema(values: np.ndarray, period: int) -> np.ndarray:
    if len(values) == 0:
        return values.copy()
    alpha = 2.0 / (period + 1.0)
    out = np.empty_like(values, dtype=float)
    out[0] = values[0]
    for i in range(1, len(values)):
        out[i] = out[i - 1] + alpha * (values[i] - out[i - 1])
    return out


def _rsi(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), 50.0, dtype=float)
    if len(values) <= period:
        return out
    gains = np.zeros(len(values), dtype=float)
    losses = np.zeros(len(values), dtype=float)
    for i in range(1, len(values)):
        diff = values[i] - values[i - 1]
        if diff > 0:
            gains[i] = diff
        elif diff < 0:
            losses[i] = -diff
    avg_gain = gains[1 : period + 1].mean()
    avg_loss = losses[1 : period + 1].mean()

    def value(gain: float, loss: float) -> float:
        if loss == 0:
            return 50.0 if gain == 0 else 100.0
        return 100.0 - 100.0 / (1.0 + gain / loss)

    out[period] = value(avg_gain, avg_loss)
    for i in range(period + 1, len(values)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i] = value(avg_gain, avg_loss)
    return out


def _macd_hist(values: np.ndarray) -> np.ndarray:
    ema12 = _ema(values, 12)
    ema26 = _ema(values, 26)
    dif = ema12 - ema26
    dea = _ema(dif, 9)
    return (dif - dea) * 2.0


def _atr_pct(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(closes)
    out = np.zeros(n, dtype=float)
    if n == 0:
        return out
    tr = highs - lows
    for i in range(1, n):
        tr[i] = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
    if n < period:
        return out
    running = tr[:period].sum()
    out[period - 1] = running / period
    for i in range(period, n):
        running += tr[i] - tr[i - period]
        out[i] = running / period
    return np.where(closes > 0, out / closes * 100.0, 0.0)


def _bollinger(values: np.ndarray, period: int = 20) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n = len(values)
    mid = np.zeros(n, dtype=float)
    upper = np.zeros(n, dtype=float)
    lower = np.zeros(n, dtype=float)
    for i in range(period - 1, n):
        window = values[i - period + 1 : i + 1]
        mean = window.mean()
        std = window.std()
        mid[i] = mean
        upper[i] = mean + 2.0 * std
        lower[i] = mean - 2.0 * std
    return upper, mid, lower


def _std(values: np.ndarray) -> float:
    if len(values) <= 1:
        return 0.0
    return float(np.std(values, ddof=0))


def build_feature_table(
    daily: Sequence[DailyBar],
) -> tuple[list[date], np.ndarray, np.ndarray]:
    """Return dates, features and open-to-close target return (percent)."""
    ordered = sorted(daily, key=lambda bar: bar.day)
    n = len(ordered)
    if n <= MIN_HISTORY:
        return [], np.empty((0, len(FEATURE_NAMES)), dtype=float), np.empty(0, dtype=float)
    opens = np.asarray([bar.open for bar in ordered], dtype=float)
    highs = np.asarray([bar.high for bar in ordered], dtype=float)
    lows = np.asarray([bar.low for bar in ordered], dtype=float)
    closes = np.asarray([bar.close for bar in ordered], dtype=float)
    returns = np.zeros(n, dtype=float)
    for i in range(1, n):
        if closes[i - 1] > 0:
            returns[i] = closes[i] / closes[i - 1] - 1.0
    ema20 = _ema(closes, 20)
    ema50 = _ema(closes, 50)
    rsi14 = _rsi(closes, 14)
    macd_hist = _macd_hist(closes)
    atr14 = _atr_pct(highs, lows, closes, 14)
    bb_upper, bb_mid, bb_lower = _bollinger(closes, 20)

    dates: list[date] = []
    rows: list[list[float]] = []
    targets: list[float] = []
    for i in range(MIN_HISTORY, n):
        p = i - 1
        if closes[p] <= 0 or opens[i] <= 0:
            continue
        band = bb_upper[p] - bb_lower[p]
        bb_pos = (closes[p] - bb_mid[p]) / band if band > 1e-9 else 0.0
        rng = (highs[p - 19 : p + 1].max() - lows[p - 19 : p + 1].min()) / closes[p]
        row = [
            closes[p] / closes[p - 1] - 1.0,
            closes[p] / closes[p - 3] - 1.0,
            closes[p] / closes[p - 5] - 1.0,
            closes[p] / closes[p - 10] - 1.0,
            closes[p] / closes[p - 20] - 1.0,
            closes[p] / ema20[p] - 1.0 if ema20[p] > 0 else 0.0,
            closes[p] / ema50[p] - 1.0 if ema50[p] > 0 else 0.0,
            rsi14[p] / 100.0,
            macd_hist[p] / closes[p],
            atr14[p],
            bb_pos,
            _std(returns[p - 4 : p + 1]),
            _std(returns[p - 19 : p + 1]),
            rng,
            opens[p] / closes[p - 1] - 1.0,
            closes[p] / opens[p] - 1.0 if opens[p] > 0 else 0.0,
            opens[i] / closes[p] - 1.0,
            math.sin(2.0 * math.pi * ordered[i].day.weekday() / 5.0),
            math.cos(2.0 * math.pi * ordered[i].day.weekday() / 5.0),
        ]
        target = (closes[i] / opens[i] - 1.0) * 100.0
        dates.append(ordered[i].day)
        rows.append(row)
        targets.append(target)
    if not rows:
        return [], np.empty((0, len(FEATURE_NAMES)), dtype=float), np.empty(0, dtype=float)
    return dates, np.asarray(rows, dtype=float), np.asarray(targets, dtype=float)


@dataclass(slots=True)
class NeuralPredictor:
    feature_names: tuple[str, ...]
    mean: np.ndarray
    std: np.ndarray
    layers: list[dict[str, Any]]
    model_type: str = "regression"
    threshold_pct: float = 0.55
    train_end: str = ""
    metrics: dict[str, Any] | None = None

    def predict(self, features: Sequence[float]) -> float:
        x = (np.asarray(features, dtype=float) - self.mean) / self.std
        for layer in self.layers:
            weights = np.asarray(layer["W"], dtype=float)
            bias = np.asarray(layer["b"], dtype=float)
            x = x @ weights + bias
            activation = layer.get("activation", "linear")
            if activation == "relu":
                x = np.maximum(x, 0.0)
            elif activation == "tanh":
                x = np.tanh(x)
            elif activation == "sigmoid":
                x = 1.0 / (1.0 + np.exp(-x))
        value = float(x.reshape(-1)[0])
        if self.model_type == "classification":
            # Stored layers already end with sigmoid for classification.
            return value * 100.0
        return value

    def predict_many(self, rows: np.ndarray) -> np.ndarray:
        if len(rows) == 0:
            return np.empty(0, dtype=float)
        x = (np.asarray(rows, dtype=float) - self.mean) / self.std
        for layer in self.layers:
            x = x @ np.asarray(layer["W"], dtype=float) + np.asarray(layer["b"], dtype=float)
            activation = layer.get("activation", "linear")
            if activation == "relu":
                x = np.maximum(x, 0.0)
            elif activation == "tanh":
                x = np.tanh(x)
            elif activation == "sigmoid":
                x = 1.0 / (1.0 + np.exp(-x))
        return x.reshape(-1)


def _read_payload(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _load_cached(path_str: str, mtime_ns: int) -> NeuralPredictor | None:
    path = Path(path_str)
    if not path.exists():
        return None
    payload = _read_payload(path)
    return NeuralPredictor(
        feature_names=tuple(payload.get("feature_names", FEATURE_NAMES)),
        mean=np.asarray(payload["mean"], dtype=float),
        std=np.asarray(payload["std"], dtype=float),
        layers=list(payload["layers"]),
        model_type=str(payload.get("model_type", "regression")),
        threshold_pct=float(payload.get("threshold_pct", 0.55)),
        train_end=str(payload.get("train_end", "")),
        metrics=payload.get("metrics"),
    )


def load_predictor(path: Path | None = None) -> NeuralPredictor | None:
    target = path or MODEL_PATH
    if not target.exists():
        return None
    return _load_cached(str(target.resolve()), target.stat().st_mtime_ns)


def predict_daily_returns(
    predictor: NeuralPredictor,
    dates: Sequence[date],
    rows: np.ndarray,
) -> dict[date, float]:
    values = predictor.predict_many(rows)
    return {day: float(value) for day, value in zip(dates, values)}


def predict_bars(
    bars: Sequence[Bar],
    daily: Sequence[DailyBar],
    predictor: NeuralPredictor | None = None,
) -> list[float | None]:
    """Predict each bar's day using only prior completed daily bars and today's open."""
    predictor = predictor or load_predictor()
    if predictor is None:
        return [None] * len(bars)
    dates, rows, _targets = build_feature_table(daily)
    if not dates:
        return [None] * len(bars)
    predictions = predict_daily_returns(predictor, dates, rows)
    return [predictions.get(bar.ts.date()) for bar in bars]
