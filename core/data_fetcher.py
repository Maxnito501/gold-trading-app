"""Real-time and historical market data fetcher for XAU/USD, USD/THB, and Thai Gold Association."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
import pandas as pd
import yfinance as yf
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# Timeframe mapping to yfinance (period, interval) and Twelve Data interval
TIMEFRAME_MAP = {
    "15m": {"yf_period": "5d", "yf_interval": "15m", "td_interval": "15min"},
    "1h": {"yf_period": "1mo", "yf_interval": "1h", "td_interval": "1h"},
    "4h": {"yf_period": "3mo", "yf_interval": "1h", "td_interval": "4h"},
    "1d": {"yf_period": "1y", "yf_interval": "1d", "td_interval": "1day"},
    "1w": {"yf_period": "3y", "yf_interval": "1wk", "td_interval": "1week"},
}


@dataclass
class MarketSnapshot:
    """Current live market snapshot across Spot, FX, and Thai Gold."""

    timestamp_utc: str
    xau_usd: float
    xau_source: str
    usd_thb: float
    fx_source: str
    gta_bar_buy: float | None
    gta_bar_sell: float | None
    gta_ornament_buy: float | None
    gta_ornament_sell: float | None
    gta_updated_at: str | None
    gta_source: str | None
    is_weekend_proxy: bool = False
    market_closed: bool = False


def _normalize_yf_df(df: pd.DataFrame) -> pd.DataFrame:
    """Flatten MultiIndex columns from yfinance and ensure standard OHLCV columns."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = [col[0] for col in out.columns]
    keep = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in out.columns]
    out = out[keep].dropna(subset=["Open", "High", "Low", "Close"])
    if out.index.tz is None:
        out.index = out.index.tz_localize("UTC")
    else:
        out.index = out.index.tz_convert("UTC")
    return out


def _resample_4h(df_1h: pd.DataFrame) -> pd.DataFrame:
    """Resample 1h OHLCV dataframe into 4h bars."""
    if df_1h.empty:
        return df_1h
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
    if "Volume" in df_1h.columns:
        agg["Volume"] = "sum"
    return df_1h.resample("4h").agg(agg).dropna(subset=["Open", "High", "Low", "Close"])


async def fetch_twelve_data_candles(
    symbol: str, interval: str, api_key: str, outputsize: int = 200
) -> pd.DataFrame:
    """Fetch OHLCV candles from Twelve Data REST API."""
    if not api_key:
        return pd.DataFrame()
    url = "https://api.twelvedata.com/time_series"
    params = {
        "symbol": symbol,
        "interval": interval,
        "outputsize": outputsize,
        "apikey": api_key,
        "timezone": "UTC",
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, params=params)
            data = resp.json()
        values = data.get("values")
        if not values:
            return pd.DataFrame()
        df = pd.DataFrame(values)
        df["datetime"] = pd.to_datetime(df["datetime"], utc=True)
        df = df.set_index("datetime").sort_index()
        df = df.rename(
            columns={
                "open": "Open",
                "high": "High",
                "low": "Low",
                "close": "Close",
                "volume": "Volume",
            }
        )
        for col in ("Open", "High", "Low", "Close"):
            df[col] = df[col].astype(float)
        if "Volume" in df.columns:
            df["Volume"] = df["Volume"].astype(float)
        else:
            df["Volume"] = 0.0
        return df
    except Exception as exc:
        logger.warning("Twelve Data fetch failed for %s: %s", symbol, exc)
        return pd.DataFrame()


def fetch_yfinance_candles(symbol: str, timeframe: str) -> pd.DataFrame:
    """Fetch OHLCV candles from Yahoo Finance."""
    tf = TIMEFRAME_MAP.get(timeframe, TIMEFRAME_MAP["1h"])
    try:
        raw = yf.download(
            symbol,
            period=tf["yf_period"],
            interval=tf["yf_interval"],
            progress=False,
            auto_adjust=False,
        )
        df = _normalize_yf_df(raw)
        if timeframe == "4h" and not df.empty:
            df = _resample_4h(df)
        return df
    except Exception as exc:
        logger.warning("yfinance fetch failed for %s (%s): %s", symbol, timeframe, exc)
        return pd.DataFrame()


async def fetch_binance_paxg_candles(timeframe: str, limit: int = 200) -> pd.DataFrame:
    """Fetch PAXG/USDT candles from Binance as 24/7 gold-backed proxy fallback."""
    interval_map = {"15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d", "1w": "1w"}
    interval = interval_map.get(timeframe, "1h")
    url = "https://api.binance.com/api/v3/klines"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                url, params={"symbol": "PAXGUSDT", "interval": interval, "limit": limit}
            )
            rows = resp.json()
        if not isinstance(rows, list) or not rows:
            return pd.DataFrame()
        records = [
            {
                "datetime": pd.to_datetime(int(r[0]), unit="ms", utc=True),
                "Open": float(r[1]),
                "High": float(r[2]),
                "Low": float(r[3]),
                "Close": float(r[4]),
                "Volume": float(r[5]),
            }
            for r in rows
        ]
        return pd.DataFrame(records).set_index("datetime").sort_index()
    except Exception as exc:
        logger.warning("Binance PAXGUSDT fetch failed: %s", exc)
        return pd.DataFrame()


async def fetch_spot_candles(
    timeframe: str = "1h",
    twelve_data_key: str = "",
    use_paxg_proxy: bool = False,
) -> tuple[pd.DataFrame, str, bool, bool]:
    """Fetch Gold Spot OHLCV candles with multi-source fallback.

    Returns: (dataframe, source_name, is_weekend_proxy, market_closed)
    """
    tf = TIMEFRAME_MAP.get(timeframe, TIMEFRAME_MAP["1h"])
    if twelve_data_key:
        df = await fetch_twelve_data_candles("XAU/USD", tf["td_interval"], twelve_data_key)
        if not df.empty:
            return df, "TwelveData (XAU/USD)", False, False

    # Prefer XAUUSD=X (Spot) first, then GC=F (COMEX Futures) on Yahoo Finance
    for sym, label in (("XAUUSD=X", "Yahoo Finance (XAUUSD=X)"), ("GC=F", "Yahoo Finance (GC=F)")):
        df = fetch_yfinance_candles(sym, timeframe)
        if not df.empty:
            age_hours = (datetime.now(timezone.utc) - df.index[-1].to_pydatetime()).total_seconds() / 3600.0
            is_stale = age_hours > 6.0 and timeframe in ("15m", "1h")
            if is_stale:
                if use_paxg_proxy:
                    paxg = await fetch_binance_paxg_candles(timeframe)
                    if not paxg.empty:
                        return paxg, "Binance PAXG/USDT (24/7 Gold Proxy)", True, False
                return df, f"{label} (ตลาดปิด)", False, True
            return df, label, False, False

    if use_paxg_proxy:
        paxg = await fetch_binance_paxg_candles(timeframe)
        if not paxg.empty:
            return paxg, "Binance PAXG/USDT (24/7 Gold Proxy)", True, False

    return pd.DataFrame(), "Unavailable", False, True


async def fetch_usd_thb_rate(twelve_data_key: str = "") -> tuple[float, str]:
    """Fetch latest USD/THB exchange rate."""
    if twelve_data_key:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    "https://api.twelvedata.com/price",
                    params={"symbol": "USD/THB", "apikey": twelve_data_key},
                )
                data = resp.json()
                if "price" in data:
                    return float(data["price"]), "TwelveData (USD/THB)"
        except Exception as exc:
            logger.warning("TwelveData USD/THB failed: %s", exc)

    try:
        df = fetch_yfinance_candles("THB=X", "15m")
        if not df.empty:
            return round(float(df["Close"].iloc[-1]), 4), "Yahoo Finance (THB=X)"
    except Exception as exc:
        logger.warning("Yahoo THB=X failed: %s", exc)

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get("https://open.er-api.com/v6/latest/USD")
            data = resp.json()
            thb = data.get("rates", {}).get("THB")
            if thb:
                return round(float(thb), 4), "ExchangeRate-API (USD/THB)"
    except Exception as exc:
        logger.warning("open.er-api USD/THB failed: %s", exc)

    return 0.0, "Unavailable"


def _parse_number(text: str) -> float | None:
    cleaned = text.replace(",", "").replace("บาท", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


async def fetch_thai_gold_association() -> dict[str, Any]:
    """Fetch official Thai Gold Traders Association prices via chnwt API with goldtraders.or.th fallback."""
    # 1. Primary: api.chnwt.dev/thai-gold-api/latest (live mirror of goldtraders.or.th)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get("https://api.chnwt.dev/thai-gold-api/latest")
            if resp.status_code == 200:
                payload = resp.json()
                if payload.get("status") == "success":
                    r = payload.get("response", {})
                    price = r.get("price", {})
                    bar = price.get("gold_bar", {})
                    orn = price.get("gold", {})
                    bar_buy = _parse_number(str(bar.get("buy", "")))
                    bar_sell = _parse_number(str(bar.get("sell", "")))
                    if bar_buy and bar_sell:
                        upd = f"{r.get('update_date', '')} {r.get('update_time', '')}".strip()
                        return {
                            "bar_buy": bar_buy,
                            "bar_sell": bar_sell,
                            "ornament_buy": _parse_number(str(orn.get("buy", ""))),
                            "ornament_sell": _parse_number(str(orn.get("sell", ""))),
                            "updated_at": upd or None,
                            "source": "สมาคมค้าทองคำ (thai-gold-api)",
                        }
    except Exception as exc:
        logger.warning("api.chnwt.dev thai-gold-api failed: %s", exc)

    # 2. Secondary: direct scrape from goldtraders.or.th
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
    }
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            resp = await client.get("https://www.goldtraders.or.th/", headers=headers)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                bar_sell = soup.select_one("#DetailPlace_uc_goldprices1_lblBLSell")
                bar_buy = soup.select_one("#DetailPlace_uc_goldprices1_lblBLBuy")
                orn_sell = soup.select_one("#DetailPlace_uc_goldprices1_lblOMSell")
                orn_buy = soup.select_one("#DetailPlace_uc_goldprices1_lblOMBuy")
                as_time = soup.select_one("#DetailPlace_uc_goldprices1_lblAsTime")
                if bar_sell and bar_buy:
                    return {
                        "bar_buy": _parse_number(bar_buy.get_text()),
                        "bar_sell": _parse_number(bar_sell.get_text()),
                        "ornament_buy": _parse_number(orn_buy.get_text()) if orn_buy else None,
                        "ornament_sell": _parse_number(orn_sell.get_text()) if orn_sell else None,
                        "updated_at": as_time.get_text(strip=True) if as_time else None,
                        "source": "สมาคมค้าทองคำ (goldtraders.or.th)",
                    }
    except Exception as exc:
        logger.warning("goldtraders.or.th scrape failed: %s", exc)

    return {
        "bar_buy": None,
        "bar_sell": None,
        "ornament_buy": None,
        "ornament_sell": None,
        "updated_at": None,
        "source": "Unavailable",
    }


async def fetch_market_snapshot(
    twelve_data_key: str = "", use_paxg_proxy: bool = False
) -> tuple[MarketSnapshot, pd.DataFrame]:
    """Fetch live snapshot and 1h spot candles in one coordinated call."""
    spot_df, xau_source, is_proxy, market_closed = await fetch_spot_candles(
        "1h", twelve_data_key, use_paxg_proxy=use_paxg_proxy
    )
    xau_usd = round(float(spot_df["Close"].iloc[-1]), 2) if not spot_df.empty else 0.0
    usd_thb, fx_source = await fetch_usd_thb_rate(twelve_data_key)
    gta = await fetch_thai_gold_association()

    snapshot = MarketSnapshot(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        xau_usd=xau_usd,
        xau_source=xau_source,
        usd_thb=usd_thb,
        fx_source=fx_source,
        gta_bar_buy=gta["bar_buy"],
        gta_bar_sell=gta["bar_sell"],
        gta_ornament_buy=gta["ornament_buy"],
        gta_ornament_sell=gta["ornament_sell"],
        gta_updated_at=gta["updated_at"],
        gta_source=gta["source"],
        is_weekend_proxy=is_proxy,
        market_closed=market_closed,
    )
    return snapshot, spot_df
