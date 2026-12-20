"""SQLite persistence layer with immutable append-only trade and signal audit logs."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from core.config import AppSettings

DB_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DB_DIR / "gold_trader.db"


def get_connection() -> sqlite3.Connection:
    """Return a SQLite connection with row_factory enabled."""
    os.makedirs(DB_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Initialize all tables and seed default settings and portfolios if absent."""
    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            payload TEXT NOT NULL
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS portfolio_state (
            portfolio_id TEXT PRIMARY KEY,
            initial_capital REAL NOT NULL,
            cash_thb REAL NOT NULL,
            gold_units_baht REAL NOT NULL,
            mode_phase TEXT NOT NULL,
            core_units_baht REAL NOT NULL DEFAULT 0,
            core_avg_cost REAL NOT NULL DEFAULT 0,
            swing_units_baht REAL NOT NULL DEFAULT 0,
            swing_entry_price REAL NOT NULL DEFAULT 0,
            swing_cash_thb REAL NOT NULL DEFAULT 0,
            last_processed_bar TEXT NOT NULL DEFAULT '',
            updated_at_utc TEXT NOT NULL
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS port_a_lots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            units_baht REAL NOT NULL,
            entry_price_thb REAL NOT NULL,
            cost_thb REAL NOT NULL,
            tp_price_thb REAL NOT NULL,
            sl_price_thb REAL NOT NULL,
            signal_tags TEXT NOT NULL,
            opened_at_utc TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'OPEN'
        )
        """
    )

    # Append-only immutable execution log
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            portfolio_id TEXT NOT NULL,
            tranche_type TEXT NOT NULL,
            side TEXT NOT NULL,
            thb_amount REAL NOT NULL,
            units_baht REAL NOT NULL,
            exec_price_thb REAL NOT NULL,
            fair_value_thb REAL NOT NULL,
            spread_thb REAL NOT NULL,
            xau_usd REAL NOT NULL,
            usd_thb REAL NOT NULL,
            realized_pnl_thb REAL,
            signal_bar_time TEXT NOT NULL,
            executed_at_utc TEXT NOT NULL,
            signal_tags TEXT NOT NULL,
            reason TEXT NOT NULL
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS signal_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mode TEXT NOT NULL,
            bar_time TEXT NOT NULL,
            recorded_at_utc TEXT NOT NULL,
            action TEXT NOT NULL,
            score INTEGER NOT NULL,
            xau_usd REAL NOT NULL,
            usd_thb REAL NOT NULL,
            fair_value_thb REAL NOT NULL,
            signal_tags TEXT NOT NULL,
            reasons TEXT NOT NULL,
            execution_note TEXT NOT NULL
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS equity_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp_utc TEXT NOT NULL,
            port_a_nav REAL NOT NULL,
            port_b_nav REAL NOT NULL,
            port_b_units REAL NOT NULL,
            thai_fair_value REAL NOT NULL
        )
        """
    )

    # Seed settings if missing
    cur.execute("SELECT payload FROM settings WHERE id = 1")
    if cur.fetchone() is None:
        default_settings = AppSettings()
        cur.execute(
            "INSERT INTO settings (id, payload) VALUES (1, ?)",
            (default_settings.model_dump_json(),),
        )

    conn.commit()
    conn.close()


def load_settings() -> AppSettings:
    """Load AppSettings from SQLite."""
    conn = get_connection()
    row = conn.execute("SELECT payload FROM settings WHERE id = 1").fetchone()
    conn.close()
    if row is None:
        return AppSettings()
    return AppSettings.model_validate_json(row["payload"])


def save_settings(settings: AppSettings) -> None:
    """Persist AppSettings to SQLite."""
    conn = get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO settings (id, payload) VALUES (1, ?)",
        (settings.model_dump_json(),),
    )
    conn.commit()
    conn.close()


def query_all(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Run a SELECT query and return list of dicts."""
    conn = get_connection()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]
