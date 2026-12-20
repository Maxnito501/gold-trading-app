"""Thai 96.5% Gold pricing engine based on XAU/USD and USD/THB."""

import pandas as pd

from core.config import THAI_GOLD_FACTOR


def calculate_thai_gold_fair_value(xau_usd: float, usd_thb: float) -> float:
    """Convert XAU/USD (per troy oz) and USD/THB into Thai 96.5% gold THB per Baht-weight."""
    if xau_usd <= 0 or usd_thb <= 0:
        return 0.0
    return round(xau_usd * usd_thb * THAI_GOLD_FACTOR, 2)


def calculate_app_bid_ask(fair_value_thb: float, spread_thb: float) -> tuple[float, float]:
    """Return realistic (bid_sell_to_app, ask_buy_from_app) prices around fair value.

    Buyers pay `ask` (higher); sellers receive `bid` (lower).
    """
    half_spread = max(0.0, spread_thb) / 2.0
    bid = round(fair_value_thb - half_spread, 2)
    ask = round(fair_value_thb + half_spread, 2)
    return bid, ask


def convert_spot_candles_to_thai(
    spot_df: pd.DataFrame, usd_thb: float, fx_series: pd.Series | None = None
) -> pd.DataFrame:
    """Convert Spot OHLC dataframe to Thai 96.5% THB/Baht-weight OHLC dataframe."""
    if spot_df is None or spot_df.empty:
        return pd.DataFrame()

    df = spot_df.copy()
    if fx_series is not None and not fx_series.empty:
        aligned_fx = fx_series.reindex(df.index, method="ffill").bfill().fillna(usd_thb)
    else:
        aligned_fx = usd_thb

    for col in ("Open", "High", "Low", "Close"):
        if col in df.columns:
            df[col] = (df[col] * aligned_fx * THAI_GOLD_FACTOR).round(2)
    return df
