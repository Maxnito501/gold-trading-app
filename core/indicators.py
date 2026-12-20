"""Technical indicators and support/resistance calculations using pure pandas/numpy (fast startup)."""

from __future__ import annotations

import numpy as np
import pandas as pd


def _ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def _sma(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(window=length).mean()


def _rsi(series: pd.Series, length: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / length, min_periods=length, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / length, min_periods=length, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


def _atr(high: pd.Series, low: pd.Series, close: pd.Series, length: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / length, min_periods=length, adjust=False).mean()


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Attach EMA, SMA, RSI, MACD, Bollinger Bands, and ATR to OHLCV dataframe."""
    if df is None or df.empty or len(df) < 30:
        return pd.DataFrame() if df is None else df.copy()

    out = df.copy()
    close = out["Close"].astype(float)
    high = out["High"].astype(float)
    low = out["Low"].astype(float)

    out["EMA_9"] = _ema(close, 9)
    out["EMA_21"] = _ema(close, 21)
    out["EMA_50"] = _ema(close, 50)
    out["SMA_50"] = _sma(close, 50)
    out["SMA_200"] = _sma(close, 200) if len(out) >= 200 else pd.NA
    out["RSI_14"] = _rsi(close, 14)
    out["ATR_14"] = _atr(high, low, close, 14)

    # MACD (12, 26, 9)
    ema12 = _ema(close, 12)
    ema26 = _ema(close, 26)
    macd_line = ema12 - ema26
    macd_signal = _ema(macd_line, 9)
    out["MACD"] = macd_line
    out["MACD_SIGNAL"] = macd_signal
    out["MACD_HIST"] = macd_line - macd_signal

    # Bollinger Bands (20, 2.0)
    bb_mid = _sma(close, 20)
    bb_std = close.rolling(window=20).std(ddof=0)
    out["BB_MID"] = bb_mid
    out["BB_UPPER"] = bb_mid + 2.0 * bb_std
    out["BB_LOWER"] = bb_mid - 2.0 * bb_std

    return out


def compute_levels(df: pd.DataFrame, lookback: int = 60) -> dict[str, float]:
    """Compute recent swing high/low, support/resistance, and Fibonacci retracements."""
    if df is None or df.empty:
        return {}
    recent = df.tail(min(lookback, len(df)))
    swing_high = float(recent["High"].max())
    swing_low = float(recent["Low"].min())
    diff = swing_high - swing_low

    prev = df.iloc[-2] if len(df) >= 2 else df.iloc[-1]
    pivot = (float(prev["High"]) + float(prev["Low"]) + float(prev["Close"])) / 3.0
    r1 = 2 * pivot - float(prev["Low"])
    s1 = 2 * pivot - float(prev["High"])

    return {
        "swing_high": round(swing_high, 2),
        "swing_low": round(swing_low, 2),
        "pivot": round(pivot, 2),
        "r1": round(r1, 2),
        "s1": round(s1, 2),
        "fib_382": round(swing_high - 0.382 * diff, 2),
        "fib_500": round(swing_high - 0.500 * diff, 2),
        "fib_618": round(swing_high - 0.618 * diff, 2),
    }
