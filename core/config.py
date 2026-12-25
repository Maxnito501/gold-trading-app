"""Configuration and default settings for the Gold Trading & Paper-Trading App."""

from pydantic import BaseModel, Field


APP_TITLE = "Gold Spot & Thai Gold Analyzer"
APP_CREDIT = "Suchat50 & AntiGravity คู่หูคู่ฮา เน้นมันไม่เน้นรวย"

# Conversion constants for Thai Gold 96.5% (1 Baht-weight = 15.244 grams)
TROY_OUNCE_TO_GRAMS = 31.1034768
THAI_GOLD_BAHT_GRAMS = 15.244
THAI_GOLD_PURITY = 96.5
SPOT_GOLD_PURITY = 99.99
THAI_GOLD_FACTOR = (THAI_GOLD_BAHT_GRAMS / TROY_OUNCE_TO_GRAMS) * (
    THAI_GOLD_PURITY / SPOT_GOLD_PURITY
)


class AppSettings(BaseModel):
    """User-configurable trading, pricing, and bot settings."""

    # Bot control
    auto_bot_enabled: bool = True
    poll_interval_seconds: int = Field(default=60, ge=15, le=3600)

    # Thai gold app pricing
    app_spread_thb: float = Field(default=80.0, ge=0.0, le=1000.0)
    twelve_data_api_key: str = ""
    use_paxg_weekend_proxy: bool = False

    # Portfolio A: Standard Fixed-Lot Swing
    port_a_initial_capital: float = Field(default=100000.0, ge=1000.0)
    port_a_lot_size: float = Field(default=20000.0, ge=500.0)
    port_a_tp_pct: float = Field(default=2.0, ge=0.2, le=50.0)
    port_a_sl_pct: float = Field(default=1.3, ge=0.2, le=50.0)
    port_a_min_spacing_pct: float = Field(default=0.5, ge=0.0, le=10.0)
    port_a_cooldown_hours: int = Field(default=4, ge=0, le=72)

    # Portfolio B: Big Entry + Reserve Averaging + Plan B (Cut 50% & Lower-Base Swing)
    port_b_initial_capital: float = Field(default=100000.0, ge=1000.0)
    port_b_lot1_size: float = Field(default=50000.0, ge=500.0)
    port_b_lot2_reserve: float = Field(default=50000.0, ge=0.0)
    port_b_avg_drop_pct: float = Field(default=2.5, ge=0.5, le=50.0)
    port_b_cut50_drop_pct: float = Field(default=4.5, ge=0.5, le=50.0)
    port_b_tp_pct: float = Field(default=2.0, ge=0.2, le=50.0)
    port_b_swing_tp_pct: float = Field(default=1.0, ge=0.2, le=50.0)

    # Optional Telegram Notifications
    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_notify_signals: bool = True
    telegram_notify_trades: bool = True

    # App Auto-Update Checker (GitHub owner/repo)
    github_repo: str = "Maxnito501/gold-trading-app"
