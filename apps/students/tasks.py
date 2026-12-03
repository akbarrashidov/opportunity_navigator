import json
import logging

import httpx
from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .models import StudentProfile
from .services import next_tasks

log = logging.getLogger(__name__)


def _send(chat_id, text, buttons):
    try:
        r = httpx.post(f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage", timeout=20, json={
            "chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True,
            "reply_markup": json.dumps({"inline_keyboard": buttons}) if buttons else None})
        return r.status_code == 200
    except httpx.HTTPError as e:
        log.warning("daily task send failed: %s", e)
        return False


def daily_message(p: StudentProfile, today=None):
    from html import escape

    today = today or timezone.localdate()
    steps = next_tasks(p, today)
    if not steps:
        return None, None
    lines, buttons = [f"☀️ <b>Bugungi vazifalar</b> · 🪙 {p.coins}\n"], []
    for s in steps[:5]:
        days = (s.due_date - today).days
        when = "bugun" if days == 0 else (f"{days} kun qoldi" if days > 0 else f"⚠️ {-days} kun kechikdi")
        lines.append(f"📌 <b>{escape(s.title)}</b>\n{escape(s.description)[:400]}\n"
                     f"<i>{escape(str(s.plan.grant))} · muddat {s.due_date:%d.%m} ({when})</i>\n")
        buttons.append([{"text": f"✅ Bajardim (+{s.coins} 🪙)", "callback_data": f"st:{s.pk}"}])
    return "\n".join(lines), buttons


@shared_task(name="students.send_daily_tasks")
def send_daily_tasks():
    sent = 0
    for p in StudentProfile.objects.filter(plans__steps__done=False, is_demo=False).distinct():
        text, buttons = daily_message(p)
        if text and _send(p.chat_id, text, buttons):
            sent += 1
    return sent


@shared_task(name="students.send_plan_reminders")
def send_plan_reminders():  # kept for old beat entries
    return send_daily_tasks()
