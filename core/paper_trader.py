"""Forward-only Auto Paper-Trading Engine for Portfolio A & Portfolio B.

Strict anti-cheat guarantees:
1. Forward-only: only executes on live ticks / newly closed bars; never backfills trades.
2. Realistic fills: BUY executes at Ask (fair_value + spread/2), SELL executes at Bid (fair_value - spread/2).
3. Immutable audit trail: every signal and trade is appended to SQLite with UTC timestamps.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from core.config import AppSettings
from core.database import get_connection, query_all
from core.notifier import send_telegram_sync
from core.signals import SignalResult


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_portfolios_initialized(settings: AppSettings) -> None:
    """Ensure PORT_A and PORT_B rows exist in portfolio_state."""
    conn = get_connection()
    now = _now_utc()
    for pid, cap in (
        ("PORT_A", settings.port_a_initial_capital),
        ("PORT_B", settings.port_b_initial_capital),
    ):
        row = conn.execute(
            "SELECT portfolio_id FROM portfolio_state WHERE portfolio_id = ?", (pid,)
        ).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO portfolio_state (
                    portfolio_id, initial_capital, cash_thb, gold_units_baht,
                    mode_phase, core_units_baht, core_avg_cost,
                    swing_units_baht, swing_entry_price, swing_cash_thb,
                    last_processed_bar, updated_at_utc
                ) VALUES (?, ?, ?, 0.0, 'IDLE', 0.0, 0.0, 0.0, 0.0, 0.0, '', ?)
                """,
                (pid, cap, cap, now),
            )
    conn.commit()
    conn.close()


def reset_portfolios(settings: AppSettings) -> None:
    """Reset both paper portfolios and clear trades/snapshots for a fresh live forward-test."""
    conn = get_connection()
    now = _now_utc()
    conn.execute("DELETE FROM port_a_lots")
    conn.execute("DELETE FROM trades")
    conn.execute("DELETE FROM signal_audit")
    conn.execute("DELETE FROM equity_snapshots")
    conn.execute("DELETE FROM portfolio_state")
    for pid, cap in (
        ("PORT_A", settings.port_a_initial_capital),
        ("PORT_B", settings.port_b_initial_capital),
    ):
        conn.execute(
            """
            INSERT INTO portfolio_state (
                portfolio_id, initial_capital, cash_thb, gold_units_baht,
                mode_phase, core_units_baht, core_avg_cost,
                swing_units_baht, swing_entry_price, swing_cash_thb,
                last_processed_bar, updated_at_utc
            ) VALUES (?, ?, ?, 0.0, 'IDLE', 0.0, 0.0, 0.0, 0.0, 0.0, '', ?)
            """,
            (pid, cap, cap, now),
        )
    conn.commit()
    conn.close()


def _log_trade(
    conn,
    portfolio_id: str,
    tranche_type: str,
    side: str,
    thb_amount: float,
    units_baht: float,
    exec_price_thb: float,
    fair_value_thb: float,
    spread_thb: float,
    xau_usd: float,
    usd_thb: float,
    realized_pnl_thb: float | None,
    signal_bar_time: str,
    signal_tags: list[str],
    reason: str,
) -> None:
    conn.execute(
        """
        INSERT INTO trades (
            portfolio_id, tranche_type, side, thb_amount, units_baht,
            exec_price_thb, fair_value_thb, spread_thb, xau_usd, usd_thb,
            realized_pnl_thb, signal_bar_time, executed_at_utc, signal_tags, reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            portfolio_id,
            tranche_type,
            side,
            round(thb_amount, 2),
            round(units_baht, 6),
            round(exec_price_thb, 2),
            round(fair_value_thb, 2),
            round(spread_thb, 2),
            round(xau_usd, 2),
            round(usd_thb, 4),
            round(realized_pnl_thb, 2) if realized_pnl_thb is not None else None,
            signal_bar_time,
            _now_utc(),
            ",".join(signal_tags),
            reason,
        ),
    )


def _log_signal_audit(
    conn,
    signal: SignalResult,
    xau_usd: float,
    usd_thb: float,
    fair_value_thb: float,
    execution_note: str,
) -> None:
    conn.execute(
        """
        INSERT INTO signal_audit (
            mode, bar_time, recorded_at_utc, action, score,
            xau_usd, usd_thb, fair_value_thb, signal_tags, reasons, execution_note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            signal.mode,
            signal.bar_time,
            _now_utc(),
            signal.action,
            signal.score,
            round(xau_usd, 2),
            round(usd_thb, 4),
            round(fair_value_thb, 2),
            ",".join(signal.tags),
            " | ".join(signal.reasons),
            execution_note,
        ),
    )


def step_paper_trading(
    settings: AppSettings,
    xau_usd: float,
    usd_thb: float,
    fair_value_thb: float,
    bid_thb: float,
    ask_thb: float,
    short_signal: SignalResult,
    long_signal: SignalResult,
    market_closed: bool = False,
) -> None:
    """Run one forward-only evaluation & execution cycle for PORT_A and PORT_B."""
    if (
        not settings.auto_bot_enabled
        or market_closed
        or fair_value_thb <= 0
        or bid_thb <= 0
        or ask_thb <= 0
    ):
        return

    ensure_portfolios_initialized(settings)
    conn = get_connection()
    now = _now_utc()

    # =========================================================================
    # PORTFOLIO A: Standard Fixed-Lot (Capital 100,000 | 20,000 per lot)
    # =========================================================================
    trades_before = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
    pa = dict(
        conn.execute(
            "SELECT * FROM portfolio_state WHERE portfolio_id = 'PORT_A'"
        ).fetchone()
    )
    open_lots = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM port_a_lots WHERE status = 'OPEN' ORDER BY id ASC"
        ).fetchall()
    ]

    # 1. Live TP / SL checks at current Bid price
    for lot in open_lots:
        close_reason = None
        tranche = None
        if bid_thb >= lot["tp_price_thb"]:
            tranche = "TP_CLOSE"
            close_reason = f"ถึงเป้าทำกำไร TP (+{settings.port_a_tp_pct}%)"
        elif bid_thb <= lot["sl_price_thb"]:
            tranche = "SL_CLOSE"
            close_reason = f"ตัดขาดทุน SL (-{settings.port_a_sl_pct}%)"

        if tranche:
            proceeds = lot["units_baht"] * bid_thb
            pnl = proceeds - lot["cost_thb"]
            pa["cash_thb"] += proceeds
            pa["gold_units_baht"] = max(0.0, pa["gold_units_baht"] - lot["units_baht"])
            conn.execute("UPDATE port_a_lots SET status = 'CLOSED' WHERE id = ?", (lot["id"],))
            _log_trade(
                conn,
                "PORT_A",
                tranche,
                "SELL",
                proceeds,
                lot["units_baht"],
                bid_thb,
                fair_value_thb,
                settings.app_spread_thb,
                xau_usd,
                usd_thb,
                pnl,
                short_signal.bar_time or now,
                lot["signal_tags"].split(",") if lot["signal_tags"] else [],
                close_reason,
            )

    # 2. Closed-bar Signal execution for PORT_A
    is_new_short_bar = (
        bool(short_signal.bar_time) and short_signal.bar_time != pa["last_processed_bar"]
    )
    if is_new_short_bar:
        exec_note = "HOLD (ไม่มีสัญญาณเข้า-ออก)"
        if short_signal.action == "BUY":
            lot_cost = settings.port_a_lot_size

            # Guard 1: Edge Trigger (only buy on transition into BUY, not repeated BUY bars)
            prev_audit = conn.execute(
                "SELECT action FROM signal_audit WHERE mode = 'short_term' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            already_in_buy_streak = prev_audit is not None and prev_audit["action"] == "BUY"

            # Guard 2: Minimum price spacing from currently open lots
            current_open = [
                dict(r)
                for r in conn.execute(
                    "SELECT entry_price_thb FROM port_a_lots WHERE status = 'OPEN' ORDER BY id DESC"
                ).fetchall()
            ]
            too_close = False
            if current_open and settings.port_a_min_spacing_pct > 0:
                min_dist = min(
                    abs(ask_thb - l["entry_price_thb"]) / l["entry_price_thb"] * 100.0
                    for l in current_open
                )
                too_close = min_dist < settings.port_a_min_spacing_pct

            # Guard 3: Cooldown hours since last PORT_A BUY
            in_cooldown = False
            if settings.port_a_cooldown_hours > 0:
                last_buy = conn.execute(
                    "SELECT executed_at_utc FROM trades WHERE portfolio_id = 'PORT_A' AND side = 'BUY' ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if last_buy:
                    last_dt = datetime.fromisoformat(last_buy["executed_at_utc"])
                    elapsed_h = (datetime.now(timezone.utc) - last_dt).total_seconds() / 3600.0
                    in_cooldown = elapsed_h < settings.port_a_cooldown_hours

            if already_in_buy_streak:
                exec_note = "PORT_A ข้าม BUY (สัญญาณ BUY ต่อเนื่อง รอรอบใหม่)"
            elif too_close:
                exec_note = f"PORT_A ข้าม BUY (ราคาใกล้ไม้เดิม < {settings.port_a_min_spacing_pct}%)"
            elif in_cooldown:
                exec_note = f"PORT_A ข้าม BUY (ติด Cooldown {settings.port_a_cooldown_hours} ชม.)"
            elif pa["cash_thb"] >= lot_cost:
                units = lot_cost / ask_thb
                tp_p = ask_thb * (1.0 + settings.port_a_tp_pct / 100.0)
                sl_p = ask_thb * (1.0 - settings.port_a_sl_pct / 100.0)
                pa["cash_thb"] -= lot_cost
                pa["gold_units_baht"] += units
                conn.execute(
                    """
                    INSERT INTO port_a_lots (
                        units_baht, entry_price_thb, cost_thb,
                        tp_price_thb, sl_price_thb, signal_tags, opened_at_utc, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'OPEN')
                    """,
                    (units, ask_thb, lot_cost, tp_p, sl_p, ",".join(short_signal.tags), now),
                )
                _log_trade(
                    conn,
                    "PORT_A",
                    "LOT",
                    "BUY",
                    lot_cost,
                    units,
                    ask_thb,
                    fair_value_thb,
                    settings.app_spread_thb,
                    xau_usd,
                    usd_thb,
                    None,
                    short_signal.bar_time,
                    short_signal.tags,
                    f"สัญญาณซื้อ ({short_signal.label}): " + "; ".join(short_signal.reasons),
                )
                exec_note = f"PORT_A ซื้อ 1 ไม้ ({lot_cost:,.0f} บ.) @ {ask_thb:,.2f}"
            else:
                exec_note = "PORT_A ข้ามสัญญาณ BUY (เงินสดไม่พอ ครบ 5 ไม้แล้ว)"

        elif short_signal.action == "SELL":
            remaining_open = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM port_a_lots WHERE status = 'OPEN' ORDER BY id ASC"
                ).fetchall()
            ]
            if remaining_open:
                lot = remaining_open[0]
                proceeds = lot["units_baht"] * bid_thb
                pnl = proceeds - lot["cost_thb"]
                pa["cash_thb"] += proceeds
                pa["gold_units_baht"] = max(0.0, pa["gold_units_baht"] - lot["units_baht"])
                conn.execute(
                    "UPDATE port_a_lots SET status = 'CLOSED' WHERE id = ?", (lot["id"],)
                )
                _log_trade(
                    conn,
                    "PORT_A",
                    "SIGNAL_SELL",
                    "SELL",
                    proceeds,
                    lot["units_baht"],
                    bid_thb,
                    fair_value_thb,
                    settings.app_spread_thb,
                    xau_usd,
                    usd_thb,
                    pnl,
                    short_signal.bar_time,
                    short_signal.tags,
                    f"สัญญาณขาย ({short_signal.label}): " + "; ".join(short_signal.reasons),
                )
                exec_note = f"PORT_A ขายปิด 1 ไม้ @ {bid_thb:,.2f} (PnL {pnl:+,.2f})"
            else:
                exec_note = "PORT_A ข้ามสัญญาณ SELL (ไม่มีไม้ถืออยู่)"

        _log_signal_audit(conn, short_signal, xau_usd, usd_thb, fair_value_thb, exec_note)
        pa["last_processed_bar"] = short_signal.bar_time

    conn.execute(
        """
        UPDATE portfolio_state
        SET cash_thb = ?, gold_units_baht = ?, last_processed_bar = ?, updated_at_utc = ?
        WHERE portfolio_id = 'PORT_A'
        """,
        (pa["cash_thb"], pa["gold_units_baht"], pa["last_processed_bar"], now),
    )

    # =========================================================================
    # PORTFOLIO B: Big Entry (50,000) + Reserve Averaging (50,000) + Plan B
    # =========================================================================
    pb = dict(
        conn.execute(
            "SELECT * FROM portfolio_state WHERE portfolio_id = 'PORT_B'"
        ).fetchone()
    )
    phase = pb["mode_phase"]
    is_new_b_bar = (
        bool(short_signal.bar_time) and short_signal.bar_time != pb["last_processed_bar"]
    )
    bar_ref = short_signal.bar_time or now

    # Helper for full exit of Portfolio B
    def _close_all_port_b(reason_txt: str, tranche_name: str) -> None:
        total_units = pb["core_units_baht"] + pb["swing_units_baht"]
        if total_units <= 0:
            return
        proceeds = total_units * bid_thb
        total_invested = pb["initial_capital"] - pb["cash_thb"] - pb["swing_cash_thb"]
        pnl = (pb["cash_thb"] + pb["swing_cash_thb"] + proceeds) - pb["initial_capital"]
        _log_trade(
            conn,
            "PORT_B",
            tranche_name,
            "SELL",
            proceeds,
            total_units,
            bid_thb,
            fair_value_thb,
            settings.app_spread_thb,
            xau_usd,
            usd_thb,
            pnl,
            bar_ref,
            short_signal.tags,
            reason_txt,
        )
        pb["cash_thb"] = pb["cash_thb"] + pb["swing_cash_thb"] + proceeds
        pb["swing_cash_thb"] = 0.0
        pb["core_units_baht"] = 0.0
        pb["core_avg_cost"] = 0.0
        pb["swing_units_baht"] = 0.0
        pb["swing_entry_price"] = 0.0
        pb["gold_units_baht"] = 0.0
        pb["mode_phase"] = "IDLE"

    if phase == "IDLE":
        if is_new_b_bar and (short_signal.action == "BUY" or long_signal.action == "BUY"):
            lot1 = min(settings.port_b_lot1_size, pb["cash_thb"])
            if lot1 > 0:
                units = lot1 / ask_thb
                pb["cash_thb"] -= lot1
                pb["core_units_baht"] = units
                pb["core_avg_cost"] = ask_thb
                pb["gold_units_baht"] = units
                pb["mode_phase"] = "HOLDING_LOT1"
                _log_trade(
                    conn,
                    "PORT_B",
                    "LOT1",
                    "BUY",
                    lot1,
                    units,
                    ask_thb,
                    fair_value_thb,
                    settings.app_spread_thb,
                    xau_usd,
                    usd_thb,
                    None,
                    bar_ref,
                    short_signal.tags,
                    f"เข้าไม้ใหญ่ไม้แรก {lot1:,.0f} บ. (กันสำรองไว้อีก {pb['cash_thb']:,.0f} บ.)",
                )

    elif phase == "HOLDING_LOT1":
        tp_target = pb["core_avg_cost"] * (1.0 + settings.port_b_tp_pct / 100.0)
        avg_trigger = pb["core_avg_cost"] * (1.0 - settings.port_b_avg_drop_pct / 100.0)
        cut50_trigger = pb["core_avg_cost"] * (1.0 - settings.port_b_cut50_drop_pct / 100.0)

        if bid_thb >= tp_target:
            _close_all_port_b(
                f"ไม้แรกถึงเป้าทำกำไร (+{settings.port_b_tp_pct}%) ปิดจบทั้งพอร์ต", "TP_CLOSE"
            )
        elif bid_thb <= avg_trigger and is_new_b_bar and short_signal.score >= 15 and pb["cash_thb"] > 0:
            lot2 = min(settings.port_b_lot2_reserve, pb["cash_thb"])
            units2 = lot2 / ask_thb
            old_cost_total = pb["core_units_baht"] * pb["core_avg_cost"]
            new_total_units = pb["core_units_baht"] + units2
            pb["cash_thb"] -= lot2
            pb["core_units_baht"] = new_total_units
            pb["core_avg_cost"] = (old_cost_total + lot2) / new_total_units
            pb["gold_units_baht"] = new_total_units
            pb["mode_phase"] = "HOLDING_ALL_IN"
            _log_trade(
                conn,
                "PORT_B",
                "LOT2_AVG",
                "BUY",
                lot2,
                units2,
                ask_thb,
                fair_value_thb,
                settings.app_spread_thb,
                xau_usd,
                usd_thb,
                None,
                bar_ref,
                short_signal.tags,
                f"ย่อถึงโซนถัว (-{settings.port_b_avg_drop_pct}%) + มีสัญญาณกลับตัว ถัวไม้ 2 ({lot2:,.0f} บ.)",
            )
        elif bid_thb <= cut50_trigger and short_signal.action != "BUY":
            # Severe drop without reversal: trigger Plan B Cut 50%
            sell_units = pb["core_units_baht"] * 0.5
            proceeds = sell_units * bid_thb
            cost_basis = sell_units * pb["core_avg_cost"]
            pnl = proceeds - cost_basis
            pb["core_units_baht"] -= sell_units
            pb["swing_cash_thb"] += proceeds
            pb["gold_units_baht"] = pb["core_units_baht"]
            pb["mode_phase"] = "PLAN_B_CUT50_WAIT_BASE"
            _log_trade(
                conn,
                "PORT_B",
                "PLAN_B_CUT50",
                "SELL",
                proceeds,
                sell_units,
                bid_thb,
                fair_value_thb,
                settings.app_spread_thb,
                xau_usd,
                usd_thb,
                pnl,
                bar_ref,
                short_signal.tags,
                f"ลงแรงเกิน -{settings.port_b_cut50_drop_pct}% ยังไม่กลับตัว ขาย 50% เตรียมหมุนฐานล่าง (แผน B)",
            )

    elif phase == "HOLDING_ALL_IN":
        tp_target = pb["core_avg_cost"] * (1.0 + settings.port_b_tp_pct / 100.0)
        cut50_trigger = pb["core_avg_cost"] * (1.0 - settings.port_b_cut50_drop_pct / 100.0)

        if bid_thb >= tp_target:
            _close_all_port_b(
                f"หลังถัวไม้ 2 ราคาฟื้นถึงเป้ากำไร (+{settings.port_b_tp_pct}%) ปิดจบทั้งหมด", "TP_CLOSE"
            )
        elif bid_thb <= cut50_trigger and short_signal.action != "BUY":
            sell_units = pb["core_units_baht"] * 0.5
            proceeds = sell_units * bid_thb
            pnl = proceeds - (sell_units * pb["core_avg_cost"])
            pb["core_units_baht"] -= sell_units
            pb["swing_cash_thb"] += proceeds
            pb["gold_units_baht"] = pb["core_units_baht"]
            pb["mode_phase"] = "PLAN_B_CUT50_WAIT_BASE"
            _log_trade(
                conn,
                "PORT_B",
                "PLAN_B_CUT50",
                "SELL",
                proceeds,
                sell_units,
                bid_thb,
                fair_value_thb,
                settings.app_spread_thb,
                xau_usd,
                usd_thb,
                pnl,
                bar_ref,
                short_signal.tags,
                f"ถัวแล้วยังลงต่อเกิน -{settings.port_b_cut50_drop_pct}% ขาย 50% นำเงินรอช้อนฐานล่าง (แผน B)",
            )

    elif phase == "PLAN_B_CUT50_WAIT_BASE":
        # Wait for rebound buy signal on closed bar to accumulate lower-base units
        if is_new_b_bar and short_signal.action == "BUY" and pb["swing_cash_thb"] > 100:
            cash_to_use = pb["swing_cash_thb"]
            new_units = cash_to_use / ask_thb
            pb["swing_cash_thb"] = 0.0
            pb["swing_units_baht"] = new_units
            pb["swing_entry_price"] = ask_thb
            pb["gold_units_baht"] = pb["core_units_baht"] + new_units
            pb["mode_phase"] = "PLAN_B_SWING_HOLDING"
            _log_trade(
                conn,
                "PORT_B",
                "PLAN_B_SWING_BUY",
                "BUY",
                cash_to_use,
                new_units,
                ask_thb,
                fair_value_thb,
                settings.app_spread_thb,
                xau_usd,
                usd_thb,
                None,
                bar_ref,
                short_signal.tags,
                f"ช้อนฐานล่างด้วยเงินก้อนแผน B ({cash_to_use:,.0f} บ.) เพิ่มหน่วย +{new_units:.4f} บาททอง",
            )

    elif phase == "PLAN_B_SWING_HOLDING":
        full_tp_target = pb["core_avg_cost"] * (1.0 + settings.port_b_tp_pct / 100.0)
        swing_tp_min = pb["swing_entry_price"] * (1.0 + settings.port_b_swing_tp_pct / 100.0)

        if bid_thb >= full_tp_target:
            _close_all_port_b(
                "ราคากลับมาเหนือทุนเดิม + เป้ากำไร ปิดจบทั้งพอร์ตพร้อมกำไรจากหน่วยสะสม!",
                "TP_CLOSE",
            )
        elif (
            bid_thb >= swing_tp_min
            and is_new_b_bar
            and (short_signal.action == "SELL" or short_signal.score <= -15)
        ):
            sell_units = pb["swing_units_baht"]
            proceeds = sell_units * bid_thb
            cost_basis = sell_units * pb["swing_entry_price"]
            pnl = proceeds - cost_basis
            pb["swing_cash_thb"] += proceeds
            pb["swing_units_baht"] = 0.0
            pb["swing_entry_price"] = 0.0
            pb["gold_units_baht"] = pb["core_units_baht"]
            pb["mode_phase"] = "PLAN_B_CUT50_WAIT_BASE"
            _log_trade(
                conn,
                "PORT_B",
                "PLAN_B_SWING_SELL",
                "SELL",
                proceeds,
                sell_units,
                bid_thb,
                fair_value_thb,
                settings.app_spread_thb,
                xau_usd,
                usd_thb,
                pnl,
                bar_ref,
                short_signal.tags,
                f"รินขายก้อนล่างทำกำไร (+{pnl:,.2f} บ.) ก่อนย่อตัว แล้วรอเก็บฐานล่างใหม่",
            )

    if is_new_b_bar:
        pb["last_processed_bar"] = short_signal.bar_time

    conn.execute(
        """
        UPDATE portfolio_state
        SET cash_thb = ?, gold_units_baht = ?, mode_phase = ?,
            core_units_baht = ?, core_avg_cost = ?,
            swing_units_baht = ?, swing_entry_price = ?, swing_cash_thb = ?,
            last_processed_bar = ?, updated_at_utc = ?
        WHERE portfolio_id = 'PORT_B'
        """,
        (
            pb["cash_thb"],
            pb["gold_units_baht"],
            pb["mode_phase"],
            pb["core_units_baht"],
            pb["core_avg_cost"],
            pb["swing_units_baht"],
            pb["swing_entry_price"],
            pb["swing_cash_thb"],
            pb["last_processed_bar"],
            now,
        ),
    )

    # Record equity snapshot
    port_a_nav = pa["cash_thb"] + (pa["gold_units_baht"] * bid_thb)
    port_b_nav = pb["cash_thb"] + pb["swing_cash_thb"] + (pb["gold_units_baht"] * bid_thb)
    conn.execute(
        """
        INSERT INTO equity_snapshots (
            timestamp_utc, port_a_nav, port_b_nav, port_b_units, thai_fair_value
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            now,
            round(port_a_nav, 2),
            round(port_b_nav, 2),
            round(pb["gold_units_baht"], 6),
            round(fair_value_thb, 2),
        ),
    )

    conn.commit()

    # Optional Telegram Notifications (sent after DB commit so logs are guaranteed)
    if settings.telegram_enabled and settings.telegram_bot_token and settings.telegram_chat_id:
        if settings.telegram_notify_signals and is_new_short_bar and short_signal.action in ("BUY", "SELL"):
            emoji = "🟢" if short_signal.action == "BUY" else "🔴"
            sig_msg = (
                f"{emoji} สัญญาณทองคำ {short_signal.action} ({short_signal.label})\n"
                f"• Spot: ${xau_usd:,.2f} | USD/THB: {usd_thb:.4f}\n"
                f"• ทองไทยทฤษฎี: {fair_value_thb:,.0f} บ. (ซื้อ {ask_thb:,.0f} / ขาย {bid_thb:,.0f})\n"
                f"• Score: {short_signal.score:+d} | RSI: {short_signal.rsi}\n"
                f"• เหตุผล: " + "; ".join(short_signal.reasons)
            )
            send_telegram_sync(settings.telegram_bot_token, settings.telegram_chat_id, sig_msg)

        if settings.telegram_notify_trades:
            new_trades = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM trades ORDER BY id ASC LIMIT -1 OFFSET ?",
                    (trades_before,),
                ).fetchall()
            ]
            for tr in new_trades:
                emoji = "🟡" if tr["side"] == "BUY" else "💰"
                pnl_line = ""
                if tr["realized_pnl_thb"] is not None:
                    pnl_line = f"\n• กำไร/ขาดทุน: {tr['realized_pnl_thb']:+,.2f} บ."
                tr_msg = (
                    f"{emoji} บอท {tr['portfolio_id']} ทำรายการ {tr['side']} ({tr['tranche_type']})\n"
                    f"• ราคา: {tr['exec_price_thb']:,.2f} บ. | จำนวน: {tr['units_baht']:.4f} บ.ทอง"
                    f"{pnl_line}\n"
                    f"• เหตุผล: {tr['reason']}"
                )
                send_telegram_sync(settings.telegram_bot_token, settings.telegram_chat_id, tr_msg)

    conn.close()


def _calc_max_drawdown(navs: list[float]) -> float:
    if not navs:
        return 0.0
    peak = navs[0]
    max_dd = 0.0
    for v in navs:
        if v > peak:
            peak = v
        if peak > 0:
            dd = (peak - v) / peak * 100.0
            if dd > max_dd:
                max_dd = dd
    return round(max_dd, 2)


def get_portfolio_summary(bid_thb: float) -> dict[str, Any]:
    """Compute live NAV, Win Rate, Profit Factor, Max Drawdown, and tag accuracy."""
    states = {
        r["portfolio_id"]: r for r in query_all("SELECT * FROM portfolio_state")
    }
    trades = query_all("SELECT * FROM trades ORDER BY id DESC LIMIT 200")
    snapshots = query_all("SELECT * FROM equity_snapshots ORDER BY id ASC LIMIT 500")
    open_lots_a = query_all("SELECT * FROM port_a_lots WHERE status = 'OPEN'")
    audits = query_all("SELECT * FROM signal_audit ORDER BY id DESC LIMIT 100")

    def _stats_for(pid: str) -> dict[str, Any]:
        st = states.get(pid, {})
        init_cap = st.get("initial_capital", 100000.0)
        cash = st.get("cash_thb", init_cap) + st.get("swing_cash_thb", 0.0)
        units = st.get("gold_units_baht", 0.0)
        gold_val = units * bid_thb if bid_thb > 0 else 0.0
        nav = cash + gold_val
        total_pnl = nav - init_cap
        total_pnl_pct = (total_pnl / init_cap * 100.0) if init_cap > 0 else 0.0

        closed = [
            t
            for t in trades
            if t["portfolio_id"] == pid and t["side"] == "SELL" and t["realized_pnl_thb"] is not None
        ]
        wins = [t for t in closed if t["realized_pnl_thb"] > 0]
        losses = [t for t in closed if t["realized_pnl_thb"] <= 0]
        win_rate = round((len(wins) / len(closed) * 100.0), 1) if closed else 0.0

        gross_win = sum(t["realized_pnl_thb"] for t in wins)
        gross_loss = abs(sum(t["realized_pnl_thb"] for t in losses))
        profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)

        nav_series = [
            s["port_a_nav"] if pid == "PORT_A" else s["port_b_nav"] for s in snapshots
        ]
        max_dd = _calc_max_drawdown(nav_series)

        # Tag accuracy breakdown
        tag_stats: dict[str, dict[str, int]] = {}
        for t in closed:
            for tag in (t.get("signal_tags") or "").split(","):
                tag = tag.strip()
                if not tag:
                    continue
                bucket = tag_stats.setdefault(tag, {"wins": 0, "total": 0})
                bucket["total"] += 1
                if t["realized_pnl_thb"] > 0:
                    bucket["wins"] += 1

        return {
            "portfolio_id": pid,
            "initial_capital": round(init_cap, 2),
            "cash_thb": round(cash, 2),
            "gold_units_baht": round(units, 4),
            "gold_value_thb": round(gold_val, 2),
            "nav_thb": round(nav, 2),
            "total_pnl_thb": round(total_pnl, 2),
            "total_pnl_pct": round(total_pnl_pct, 2),
            "closed_trades": len(closed),
            "sample_target": 30,
            "wins": len(wins),
            "losses": len(losses),
            "win_rate_pct": win_rate,
            "profit_factor": profit_factor,
            "max_drawdown_pct": max_dd,
            "mode_phase": st.get("mode_phase", "IDLE"),
            "core_avg_cost": round(st.get("core_avg_cost", 0.0), 2),
            "swing_cash_thb": round(st.get("swing_cash_thb", 0.0), 2),
            "tag_accuracy": [
                {
                    "tag": k,
                    "wins": v["wins"],
                    "total": v["total"],
                    "win_rate_pct": round(v["wins"] / v["total"] * 100.0, 1),
                }
                for k, v in tag_stats.items()
            ],
        }

    return {
        "port_a": _stats_for("PORT_A"),
        "port_b": _stats_for("PORT_B"),
        "open_lots_a": open_lots_a,
        "trades": trades,
        "signal_audit": audits,
        "equity_snapshots": snapshots,
    }
