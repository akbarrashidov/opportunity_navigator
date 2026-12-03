"""AI assistant limit: tokens per student per day (prompt + completion actually used), shared by the
Telegram bot and the website because it is keyed by the student profile."""
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone


@dataclass
class Verdict:
    ok: bool
    message: str = ""
    left_ratio: float = 1.0  # share of today's token budget still available


def _key(profile_id):
    return f"qa:tok:d:{profile_id}:{timezone.localtime():%Y%m%d}"


def tokens_today(profile_id) -> int:
    return cache.get(_key(profile_id), 0)


def _bonus_key(profile_id):
    return f"qa:tok:bonus:{profile_id}:{timezone.localtime():%Y%m%d}"


def bonus_today(profile_id) -> int:
    return cache.get(_bonus_key(profile_id), 0)


def add_bonus(profile_id, tokens: int):
    cache.set(_bonus_key(profile_id), bonus_today(profile_id) + int(tokens), 90000)


def check(profile_id) -> Verdict:
    used, cap = tokens_today(profile_id), settings.CHAT_TOKENS_PER_DAY + bonus_today(profile_id)
    if used >= cap:
        return Verdict(False, "Bugungi limitingiz tugadi. Ertaga yana so'rashingiz mumkin.", 0.0)
    return Verdict(True, left_ratio=1 - used / cap)


def record_tokens(profile_id, tokens: int) -> Verdict:
    """Add the tokens one answer used; returns the state after it."""
    if tokens:
        key = _key(profile_id)
        cache.add(key, 0, 90000)
        try:
            cache.incr(key, int(tokens))
        except ValueError:
            cache.set(key, int(tokens), 90000)
    return check(profile_id)
