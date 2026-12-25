"""Main ASGI server and background Auto Paper-Trading runner."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pandas as pd
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from core.config import APP_CREDIT, APP_TITLE, AppSettings
from core.data_fetcher import (
    MarketSnapshot,
    fetch_market_snapshot,
    fetch_spot_candles,
)
from core.database import init_db, load_settings, save_settings
from core.indicators import compute_indicators
from core.notifier import send_telegram_message
from core.updater import apply_github_update, check_for_update, get_local_info
from core.paper_trader import (
    ensure_portfolios_initialized,
    get_portfolio_summary,
    reset_portfolios,
    step_paper_trading,
)
from core.pricing import (
    calculate_app_bid_ask,
    calculate_thai_gold_fair_value,
    convert_spot_candles_to_thai,
)
from core.signals import (
    SignalResult,
    evaluate_long_term_signal,
    evaluate_short_term_signal,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("gold_app")

STATIC_DIR = Path(__file__).resolve().parent / "static"

# In-memory live cache
_state_lock = asyncio.Lock()
_live_cache: dict[str, Any] = {
    "snapshot": None,
    "fair_value_thb": 0.0,
    "bid_thb": 0.0,
    "ask_thb": 0.0,
    "premium_vs_gta": None,
    "short_signal": None,
    "long_signal": None,
    "last_error": None,
}


async def run_market_cycle() -> None:
    """Fetch latest data, evaluate signals on closed bars, and step paper-trading."""
    settings = load_settings()
    try:
        snapshot, spot_1h = await fetch_market_snapshot(
            settings.twelve_data_api_key,
            use_paxg_proxy=settings.use_paxg_weekend_proxy,
        )
        spot_1d, _, _, _ = await fetch_spot_candles(
            "1d",
            settings.twelve_data_api_key,
            use_paxg_proxy=settings.use_paxg_weekend_proxy,
        )

        fair_val = calculate_thai_gold_fair_value(snapshot.xau_usd, snapshot.usd_thb)
        bid_thb, ask_thb = calculate_app_bid_ask(fair_val, settings.app_spread_thb)

        premium_vs_gta = None
        if snapshot.gta_bar_sell and fair_val > 0:
            premium_vs_gta = round(snapshot.gta_bar_sell - fair_val, 2)

        short_sig = evaluate_short_term_signal(spot_1h)
        long_sig = evaluate_long_term_signal(spot_1d)

        step_paper_trading(
            settings=settings,
            xau_usd=snapshot.xau_usd,
            usd_thb=snapshot.usd_thb,
            fair_value_thb=fair_val,
            bid_thb=bid_thb,
            ask_thb=ask_thb,
            short_signal=short_sig,
            long_signal=long_sig,
            market_closed=snapshot.market_closed,
        )

        async with _state_lock:
            _live_cache["snapshot"] = asdict(snapshot)
            _live_cache["fair_value_thb"] = fair_val
            _live_cache["bid_thb"] = bid_thb
            _live_cache["ask_thb"] = ask_thb
            _live_cache["premium_vs_gta"] = premium_vs_gta
            _live_cache["short_signal"] = asdict(short_sig)
            _live_cache["long_signal"] = asdict(long_sig)
            _live_cache["last_error"] = None
    except Exception as exc:
        logger.exception("Market cycle error: %s", exc)
        async with _state_lock:
            _live_cache["last_error"] = str(exc)


async def _background_worker() -> None:
    """Continuously run forward-only paper trading in the background."""
    while True:
        await run_market_cycle()
        settings = load_settings()
        await asyncio.sleep(max(15, settings.poll_interval_seconds))


@asynccontextmanager
async def lifespan(app: Starlette):
    init_db()
    settings = load_settings()
    ensure_portfolios_initialized(settings)
    task = asyncio.create_task(_background_worker())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def index_page(request: Request) -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


async def api_state(request: Request) -> JSONResponse:
    settings = load_settings()
    async with _state_lock:
        cache_copy = dict(_live_cache)
    bid_thb = cache_copy.get("bid_thb") or 0.0
    portfolios = get_portfolio_summary(bid_thb)
    return JSONResponse(
        {
            "app_title": APP_TITLE,
            "credit": APP_CREDIT,
            "version": get_local_info().get("version", "1.0.0"),
            "market": cache_copy,
            "portfolios": portfolios,
            "settings": settings.model_dump(),
        }
    )


async def api_candles(request: Request) -> JSONResponse:
    timeframe = request.query_params.get("timeframe", "1h")
    market = request.query_params.get("market", "thai")
    settings = load_settings()

    df_spot, source, is_proxy, _ = await fetch_spot_candles(
        timeframe,
        settings.twelve_data_api_key,
        use_paxg_proxy=settings.use_paxg_weekend_proxy,
    )
    if df_spot.empty:
        return JSONResponse({"candles": [], "source": source, "is_proxy": is_proxy})

    usd_thb = _live_cache["snapshot"]["usd_thb"] if _live_cache.get("snapshot") else 34.5
    if usd_thb <= 0:
        usd_thb = 34.5

    df = (
        convert_spot_candles_to_thai(df_spot, usd_thb)
        if market == "thai"
        else df_spot.copy()
    )
    df = compute_indicators(df)

    candles = []
    ema9_line = []
    ema21_line = []
    bb_upper = []
    bb_lower = []

    for ts, row in df.iterrows():
        t_sec = int(ts.timestamp())
        candles.append(
            {
                "time": t_sec,
                "open": round(float(row["Open"]), 2),
                "high": round(float(row["High"]), 2),
                "low": round(float(row["Low"]), 2),
                "close": round(float(row["Close"]), 2),
            }
        )
        if "EMA_9" in row and not pd.isna(row["EMA_9"]):
            ema9_line.append({"time": t_sec, "value": round(float(row["EMA_9"]), 2)})
        if "EMA_21" in row and not pd.isna(row["EMA_21"]):
            ema21_line.append({"time": t_sec, "value": round(float(row["EMA_21"]), 2)})
        if "BB_UPPER" in row and not pd.isna(row["BB_UPPER"]):
            bb_upper.append({"time": t_sec, "value": round(float(row["BB_UPPER"]), 2)})
        if "BB_LOWER" in row and not pd.isna(row["BB_LOWER"]):
            bb_lower.append({"time": t_sec, "value": round(float(row["BB_LOWER"]), 2)})

    return JSONResponse(
        {
            "candles": candles,
            "ema9": ema9_line,
            "ema21": ema21_line,
            "bb_upper": bb_upper,
            "bb_lower": bb_lower,
            "source": source,
            "is_proxy": is_proxy,
            "market": market,
            "timeframe": timeframe,
        }
    )


async def api_refresh(request: Request) -> JSONResponse:
    await run_market_cycle()
    return await api_state(request)


async def api_update_settings(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        new_settings = AppSettings.model_validate(body)
        save_settings(new_settings)
        return JSONResponse({"ok": True, "settings": new_settings.model_dump()})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


async def api_reset(request: Request) -> JSONResponse:
    settings = load_settings()
    reset_portfolios(settings)
    await run_market_cycle()
    return await api_state(request)


async def api_test_telegram(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        token = body.get("telegram_bot_token", "")
        chat_id = body.get("telegram_chat_id", "")
        test_msg = (
            "🔔 ทดสอบการแจ้งเตือนจาก Gold Spot & Thai Gold Analyzer\n"
            "เชื่อมต่อ Telegram สำเร็จพร้อมใช้งาน!\n"
            f"Credit: {APP_CREDIT}"
        )
        ok, msg = await send_telegram_message(token, chat_id, test_msg)
        return JSONResponse({"ok": ok, "message": msg})
    except Exception as exc:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)


async def api_check_update(request: Request) -> JSONResponse:
    settings = load_settings()
    info = await check_for_update(settings.github_repo)
    return JSONResponse(info)


async def api_apply_update(request: Request) -> JSONResponse:
    settings = load_settings()
    ok, msg = await apply_github_update(settings.github_repo)
    return JSONResponse({"ok": ok, "message": msg})


routes = [
    Route("/", index_page),
    Route("/api/state", api_state, methods=["GET"]),
    Route("/api/candles", api_candles, methods=["GET"]),
    Route("/api/refresh", api_refresh, methods=["POST"]),
    Route("/api/settings", api_update_settings, methods=["POST"]),
    Route("/api/reset", api_reset, methods=["POST"]),
    Route("/api/test-telegram", api_test_telegram, methods=["POST"]),
    Route("/api/check-update", api_check_update, methods=["GET"]),
    Route("/api/apply-update", api_apply_update, methods=["POST"]),
    Mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static"),
]

app = Starlette(routes=routes, lifespan=lifespan)

if __name__ == "__main__":
    host = os.environ.get("GOLD_APP_HOST", "127.0.0.1")
    port = int(os.environ.get("GOLD_APP_PORT", "8899"))
    uvicorn.run(app, host=host, port=port, log_level="info")
