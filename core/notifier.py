"""Optional Telegram notification sender for signals and paper-trade events."""

from __future__ import annotations

import logging
import httpx

logger = logging.getLogger(__name__)


async def send_telegram_message(
    bot_token: str, chat_id: str, text: str
) -> tuple[bool, str]:
    """Send a Markdown/HTML-safe plain message via Telegram Bot API."""
    token = (bot_token or "").strip()
    cid = (chat_id or "").strip()
    if not token or not cid:
        return False, "กรุณากรอกทั้ง Bot Token และ Chat ID"

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": cid,
        "text": text,
        "disable_web_page_preview": True,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            data = resp.json()
            if resp.status_code == 200 and data.get("ok"):
                return True, "ส่งข้อความเข้า Telegram สำเร็จ!"
            desc = data.get("description") or f"HTTP {resp.status_code}"
            return False, f"ส่งไม่สำเร็จ: {desc}"
    except Exception as exc:
        logger.warning("Telegram send error: %s", exc)
        return False, f"เชื่อมต่อ Telegram ไม่ได้: {exc}"


def send_telegram_sync(bot_token: str, chat_id: str, text: str) -> tuple[bool, str]:
    """Synchronous helper used inside background paper-trading steps."""
    token = (bot_token or "").strip()
    cid = (chat_id or "").strip()
    if not token or not cid:
        return False, "Missing token or chat_id"

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": cid,
        "text": text,
        "disable_web_page_preview": True,
    }
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, json=payload)
            data = resp.json()
            if resp.status_code == 200 and data.get("ok"):
                return True, "OK"
            return False, str(data.get("description", resp.status_code))
    except Exception as exc:
        logger.warning("Telegram sync send error: %s", exc)
        return False, str(exc)
