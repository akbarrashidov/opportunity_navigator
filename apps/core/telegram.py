"""Send Telegram messages from Celery workers (plain Bot API over HTTP; the aiogram process is not needed)."""
import logging

import httpx
from django.conf import settings

log = logging.getLogger(__name__)


def send_message(chat_id: int, text: str, parse_mode: str = "HTML") -> bool:
    if not settings.TELEGRAM_BOT_TOKEN:
        log.warning("TELEGRAM_BOT_TOKEN not set; skipping message to %s", chat_id)
        return False
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        r = httpx.post(url, json={"chat_id": chat_id, "text": text[:4096], "parse_mode": parse_mode,
                                  "disable_web_page_preview": True}, timeout=20)
        return r.status_code == 200
    except httpx.HTTPError as e:
        log.warning("telegram send failed: %s", e)
        return False
