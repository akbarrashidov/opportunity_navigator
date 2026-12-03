"""Website login through the Telegram bot (no passwords): one-time token → bot confirms → web session key."""
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import StudentProfile, WebLogin, WebSession


def start_login() -> WebLogin:
    WebLogin.objects.filter(created_at__lt=timezone.now() - timedelta(days=1)).delete()
    return WebLogin.objects.create(token=secrets.token_urlsafe(24)[:32])


def bot_link(login: WebLogin) -> str:
    return f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start=login_{login.token}"


def _fresh(qs):
    return qs.filter(created_at__gte=timezone.now() - timedelta(minutes=settings.WEB_LOGIN_TTL_MIN))


def confirm_login(token: str, profile: StudentProfile) -> bool:
    """Called by the bot once the user has a verified phone and a filled profile."""
    n = _fresh(WebLogin.objects.filter(token=token, confirmed_at__isnull=True)).update(
        profile=profile, confirmed_at=timezone.now())
    return n == 1


def poll(token: str) -> dict:
    login = WebLogin.objects.filter(token=token).select_related("profile").first()
    if not login:
        return {"status": "expired"}
    if not login.confirmed_at:
        expired = login.created_at < timezone.now() - timedelta(minutes=settings.WEB_LOGIN_TTL_MIN)
        return {"status": "expired" if expired else "pending"}
    if not login.session_key:  # issue the session exactly once
        s = WebSession.objects.create(key=secrets.token_urlsafe(40)[:56], profile=login.profile)
        login.session_key = s.key
        login.save(update_fields=["session_key"])
        return {"status": "ok", "session": s.key}
    return {"status": "used"}


def profile_for(request) -> StudentProfile | None:
    h = request.META.get("HTTP_AUTHORIZATION", "")
    if not h.startswith("Bearer "):
        return None
    s = (WebSession.objects.select_related("profile")
         .filter(key=h[7:].strip(), created_at__gte=timezone.now() - timedelta(days=settings.WEB_SESSION_DAYS)).first())
    if not s:
        return None
    if s.last_seen < timezone.now() - timedelta(hours=1):
        s.save(update_fields=["last_seen"])
    return s.profile


def logout(request):
    h = request.META.get("HTTP_AUTHORIZATION", "")
    if h.startswith("Bearer "):
        WebSession.objects.filter(key=h[7:].strip()).delete()
