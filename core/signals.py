"""Closed-bar signal engine (No Repainting / No Look-ahead Bias)."""

from __future__ import annotations

from dataclasses import dataclass
import pandas as pd

from core.indicators import compute_indicators, compute_levels


@dataclass
class SignalResult:
    """Evaluated trading signal on the latest confirmed (closed) bar."""

    mode: str  # "short_term" | "long_term"
    action: str  # "BUY" | "SELL" | "HOLD"
    score: int  # -100 to +100
    label: str  # e.g. "Strong Buy", "Buy", "Neutral", "Sell"
    bar_time: str  # Timestamp of the closed bar used for decision
    close_price: float
    rsi: float | None
    atr: float | None
    reasons: list[str]
    tags: list[str]
    levels: dict[str, float]


def _safe_float(val) -> float | None:
    if val is None or pd.isna(val):
        return None
    return round(float(val), 2)


def evaluate_short_term_signal(df_raw: pd.DataFrame) -> SignalResult:
    """Evaluate short-term swing signal strictly on the last CLOSED candle (iloc[-2])."""
    df = compute_indicators(df_raw)
    levels = compute_levels(df, lookback=60)

    if df.empty or len(df) < 35:
        return SignalResult(
            mode="short_term",
            action="HOLD",
            score=0,
            label="ข้อมูลไม่พอ",
            bar_time="",
            close_price=0.0,
            rsi=None,
            atr=None,
            reasons=["รอแท่งเทียนสะสมครบ 35 แท่ง"],
            tags=[],
            levels=levels,
        )

    # Strictly use closed bar (-2) and bar before it (-3) to prevent repainting
    bar = df.iloc[-2]
    prev = df.iloc[-3]
    bar_time = df.index[-2].isoformat()

    score = 0
    reasons: list[str] = []
    tags: list[str] = []

    close = float(bar["Close"])
    ema9 = _safe_float(bar.get("EMA_9"))
    ema21 = _safe_float(bar.get("EMA_21"))
    ema50 = _safe_float(bar.get("EMA_50"))
    p_ema9 = _safe_float(prev.get("EMA_9"))
    p_ema21 = _safe_float(prev.get("EMA_21"))
    rsi = _safe_float(bar.get("RSI_14"))
    p_rsi = _safe_float(prev.get("RSI_14"))
    macd_hist = _safe_float(bar.get("MACD_HIST"))
    p_macd_hist = _safe_float(prev.get("MACD_HIST"))
    bb_lower = _safe_float(bar.get("BB_LOWER"))
    bb_upper = _safe_float(bar.get("BB_UPPER"))
    atr = _safe_float(bar.get("ATR_14"))

    # 1. EMA Trend & Cross
    if ema9 and ema21 and p_ema9 and p_ema21:
        if p_ema9 <= p_ema21 and ema9 > ema21:
            score += 35
            reasons.append("EMA 9 ตัดขึ้นเหนือ EMA 21 (Golden Cross ระยะสั้น)")
            tags.append("EMA_GOLDEN_CROSS")
        elif p_ema9 >= p_ema21 and ema9 < ema21:
            score -= 35
            reasons.append("EMA 9 ตัดลงใต้ EMA 21 (Death Cross ระยะสั้น)")
            tags.append("EMA_DEATH_CROSS")
        elif ema9 > ema21:
            score += 15
            reasons.append("แนวโน้มสั้นเป็นขาขึ้น (EMA 9 > EMA 21)")
        else:
            score -= 15
            reasons.append("แนวโน้มสั้นเป็นขาลง (EMA 9 < EMA 21)")

    if ema50:
        if close > ema50:
            score += 10
        else:
            score -= 10

    # 2. RSI Oversold / Overbought & Bounce
    if rsi is not None and p_rsi is not None:
        if rsi < 32:
            score += 30
            reasons.append(f"RSI ({rsi:.1f}) เข้าเขต Oversold (ขายมากเกินไป)")
            tags.append("RSI_OVERSOLD")
        elif p_rsi < 35 and rsi > p_rsi:
            score += 25
            reasons.append(f"RSI ดีดกลับจากโซนต่ำ ({p_rsi:.1f} -> {rsi:.1f})")
            tags.append("RSI_REBOUND")
        elif rsi > 70:
            score -= 30
            reasons.append(f"RSI ({rsi:.1f}) เข้าเขต Overbought (ซื้อมากเกินไป)")
            tags.append("RSI_OVERBOUGHT")

    # 3. MACD Momentum
    if macd_hist is not None and p_macd_hist is not None:
        if p_macd_hist <= 0 and macd_hist > 0:
            score += 25
            reasons.append("MACD Histogram พลิกเป็นบวก")
            tags.append("MACD_BULL_FLIP")
        elif p_macd_hist >= 0 and macd_hist < 0:
            score -= 25
            reasons.append("MACD Histogram พลิกเป็นลบ")
            tags.append("MACD_BEAR_FLIP")

    # 4. Bollinger Bands Mean Reversion
    if bb_lower and close <= bb_lower * 1.002:
        score += 15
        reasons.append("ราคาแตะ/หลุดกรอบล่าง Bollinger Band")
        tags.append("BB_LOWER_TOUCH")
    elif bb_upper and close >= bb_upper * 0.998:
        score -= 15
        reasons.append("ราคาแตะ/ทะลุกรอบบน Bollinger Band")
        tags.append("BB_UPPER_TOUCH")

    score = max(-100, min(100, score))
    if score >= 35:
        action = "BUY"
        label = "Strong Buy" if score >= 55 else "Buy"
    elif score <= -35:
        action = "SELL"
        label = "Strong Sell" if score <= -55 else "Sell"
    else:
        action = "HOLD"
        label = "Neutral / รอจังหวะ"

    if not reasons:
        reasons.append("ตลาดแกว่งตัวออกข้าง ยังไม่มีสัญญาณชัดเจน")

    return SignalResult(
        mode="short_term",
        action=action,
        score=score,
        label=label,
        bar_time=bar_time,
        close_price=round(close, 2),
        rsi=rsi,
        atr=atr,
        reasons=reasons,
        tags=tags,
        levels=levels,
    )


def evaluate_long_term_signal(df_raw: pd.DataFrame) -> SignalResult:
    """Evaluate long-term / gold accumulation signal on Daily closed bars."""
    df = compute_indicators(df_raw)
    levels = compute_levels(df, lookback=120)

    if df.empty or len(df) < 55:
        return SignalResult(
            mode="long_term",
            action="HOLD",
            score=0,
            label="ข้อมูลไม่พอ",
            bar_time="",
            close_price=0.0,
            rsi=None,
            atr=None,
            reasons=["รอข้อมูลรายวันครบ 55 แท่ง"],
            tags=[],
            levels=levels,
        )

    bar = df.iloc[-2]
    bar_time = df.index[-2].isoformat()
    close = float(bar["Close"])
    sma50 = _safe_float(bar.get("SMA_50"))
    sma200 = _safe_float(bar.get("SMA_200"))
    rsi = _safe_float(bar.get("RSI_14"))
    atr = _safe_float(bar.get("ATR_14"))

    score = 0
    reasons: list[str] = []
    tags: list[str] = []

    if sma50 and sma200:
        if sma50 > sma200:
            score += 20
            reasons.append("โครงสร้างใหญ่เป็นขาขึ้น (SMA 50 > SMA 200)")
        else:
            score -= 15
            reasons.append("โครงสร้างใหญ่เป็นขาลง (SMA 50 < SMA 200)")

    if sma50:
        if close > sma50:
            score += 10
        else:
            score -= 10

    if rsi is not None:
        if rsi < 38:
            score += 40
            reasons.append(f"RSI รายวัน ({rsi:.1f}) ลงโซนสะสมของถูก (< 38)")
            tags.append("DAILY_ACCUMULATE")
        elif rsi < 45:
            score += 20
            reasons.append(f"RSI รายวัน ({rsi:.1f}) ย่อตัวน่าทยอยเก็บ")
            tags.append("DAILY_DIP")
        elif rsi > 72:
            score -= 35
            reasons.append(f"RSI รายวัน ({rsi:.1f}) ร้อนแรงเกินไป เหมาะแบ่งขายทำกำไร")
            tags.append("DAILY_OVERBOUGHT")

    fib_500 = levels.get("fib_500")
    fib_618 = levels.get("fib_618")
    if fib_500 and fib_618 and fib_618 <= close <= fib_500:
        score += 25
        reasons.append("ราคาอยู่ในโซนแนวรับ Fibonacci 50%–61.8%")
        tags.append("FIBO_ZONE")

    score = max(-100, min(100, score))
    if score >= 35:
        action = "BUY"
        label = "โซนเก็บสะสม (Accumulate)"
    elif score <= -35:
        action = "SELL"
        label = "แบ่งขายทำกำไร (Take Profit)"
    else:
        action = "HOLD"
        label = "ถือรอ / รอฐาน (Hold)"

    if not reasons:
        reasons.append("ราคายังอยู่กลางกรอบระยะยาว")

    return SignalResult(
        mode="long_term",
        action=action,
        score=score,
        label=label,
        bar_time=bar_time,
        close_price=round(close, 2),
        rsi=rsi,
        atr=atr,
        reasons=reasons,
        tags=tags,
        levels=levels,
    )
