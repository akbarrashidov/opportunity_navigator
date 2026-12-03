"""Web auth via Telegram bot + the logged-in student's profile and plans (same records the bot uses)."""
from decimal import Decimal, InvalidOperation

from django.core.cache import cache
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.knowledge.models import FIELD_KEYS, Country, Grant, Level

from . import auth
from .models import Plan, PlanStep
from django.conf import settings

from .services import buy_extra_limit, create_plan, set_step_done


def _dec(v, lo, hi):
    if v in (None, ""):
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return None
    return d if lo <= d <= hi else None


def profile_json(p):
    return {
        "full_name": p.full_name, "username": p.username,
        "phone": p.phone[:-4] + "••••" if len(p.phone) > 6 else p.phone,
        "level": p.level, "field": p.field, "gpa": str(p.gpa) if p.gpa is not None else "",
        "ielts": str(p.ielts) if p.ielts is not None else "", "budget_usd_month": p.budget_usd_month or "",
        "countries": [c.iso2 for c in p.preferred_countries.all()], "onboarded": p.onboarded,
        "coins": p.coins, "coin_price_limit": settings.COIN_PRICE_EXTRA_LIMIT,
    }


def plans_json(p):
    out = []
    for plan in p.plans.select_related("grant__country").prefetch_related("steps").order_by("deadline"):
        g = plan.grant
        out.append({"id": plan.id, "deadline": plan.deadline, "feasible": plan.feasible, "assessment": plan.assessment,
                    "generated_by": plan.generated_by,
                    "grant": {"id": g.id, "title": str(g), "country_iso2": g.country.iso2 if g.country else None,
                              "country_name": str(g.country) if g.country else None},
                    "steps": [{"id": s.id, "title": s.title, "description": s.description, "hours": s.hours, "coins": s.coins,
                               "due_date": s.due_date, "done": s.done} for s in plan.steps.all()]})
    return out


def _need(request):
    p = auth.profile_for(request)
    return p, (None if p else Response({"error": "Avval Telegram orqali kiring."}, status=401))


@api_view(["POST"])
def auth_start(request):
    ip = (request.META.get("HTTP_X_FORWARDED_FOR") or request.META.get("REMOTE_ADDR") or "?").split(",")[0].strip()
    key = f"auth:rate:{ip}"
    if cache.get_or_set(key, 0, 600) >= 20:
        return Response({"error": "Juda ko'p urinish. 10 daqiqadan so'ng qayta urining."}, status=429)
    cache.incr(key)
    login = auth.start_login()
    return Response({"token": login.token, "bot_url": auth.bot_link(login)})


@api_view(["GET"])
def auth_poll(request):
    return Response(auth.poll(request.query_params.get("token", "")))


@api_view(["POST"])
def auth_logout(request):
    auth.logout(request)
    return Response({"ok": True})


@api_view(["GET", "PUT"])
def me(request):
    p, err = _need(request)
    if err:
        return err
    if request.method == "PUT":
        d = request.data
        if "level" in d:
            p.level = d["level"] if d["level"] in Level.values else ""
        if "field" in d:
            p.field = d["field"] if d["field"] in FIELD_KEYS else ""
        if "gpa" in d:
            p.gpa = _dec(d["gpa"], 0, 5)
        if "ielts" in d:
            p.ielts = _dec(d["ielts"], 0, 9)
        if "budget_usd_month" in d:
            b = _dec(d["budget_usd_month"], 0, 100000)
            p.budget_usd_month = int(b) if b is not None else None
        p.onboarded = True
        p.save()
        if "countries" in d:
            p.preferred_countries.set(Country.objects.filter(iso2__in=[str(c).upper() for c in d["countries"] or []]))
    return Response({"profile": profile_json(p), "plans": plans_json(p)})


@api_view(["POST"])
def add_plan(request):
    p, err = _need(request)
    if err:
        return err
    g = Grant.objects.filter(pk=request.data.get("grant")).first()
    if not g:
        return Response({"error": "Grant topilmadi"}, status=404)
    try:
        create_plan(p, g)
    except ValueError as e:
        return Response({"error": str(e)}, status=400)
    return Response({"plans": plans_json(p)})


@api_view(["POST", "DELETE"])
def plan_item(request, pk):
    p, err = _need(request)
    if err:
        return err
    plan = Plan.objects.filter(pk=pk, profile=p).first()
    if not plan:
        return Response({"error": "Topilmadi"}, status=404)
    if request.method == "DELETE":
        plan.delete()
    return Response({"plans": plans_json(p)})


@api_view(["POST"])
def step_item(request, pk):
    p, err = _need(request)
    if err:
        return err
    _, delta = set_step_done(p, pk, bool(request.data.get("done")))
    return Response({"plans": plans_json(p), "coins": p.coins, "delta": delta})


@api_view(["POST"])
def buy_limit(request):
    p, err = _need(request)
    if err:
        return err
    ok, msg = buy_extra_limit(p)
    return Response({"ok": ok, "message": msg, "coins": p.coins}, status=200 if ok else 400)
