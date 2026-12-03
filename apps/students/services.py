"""Deterministic grant matching (plain SQL rules, no LLM) and backward deadline plans."""
import datetime as dt

from django.conf import settings
from django.db import transaction
from django.db.models import Case, F, IntegerField, Q, Value, When
from django.utils import timezone

from apps.knowledge.models import Grant

import logging

from .models import CoinTx, Plan, PlanStep, StudentProfile

log = logging.getLogger(__name__)


def matched_grants(p: StudentProfile, today: dt.date | None = None):
    """Rules (unknown grant data never excludes; unknown student data never excludes):
    - grant open to Uzbek citizens (or unknown) and deadline not passed (or unknown)
    - level in grant.levels (or levels empty)
    - field in grant.fields_of_study (empty = all fields)
    - student GPA ≥ min_gpa, IELTS ≥ min_ielts
    - country in preferred countries (if any chosen)
    - if not full coverage: country monthly cost (USD) ≤ budget
    Ordered: full coverage first, nearest deadline first.
    """
    today = today or timezone.localdate()
    qs = Grant.objects.select_related("country").exclude(open_to_uzbek=False)
    qs = qs.filter(Q(next_deadline__isnull=True) | Q(next_deadline__gte=today))
    if p.level:
        qs = qs.filter(Q(levels=[]) | Q(levels__contains=[p.level]))
    if p.field:
        qs = qs.filter(Q(fields_of_study=[]) | Q(fields_of_study__contains=[p.field]))
    if p.gpa is not None:
        qs = qs.filter(Q(min_gpa__isnull=True) | Q(min_gpa__lte=p.gpa))
    if p.ielts is not None:
        qs = qs.filter(Q(min_ielts__isnull=True) | Q(min_ielts__lte=p.ielts))
    if p.pk:
        countries = list(p.preferred_countries.values_list("pk", flat=True))
        if countries:
            qs = qs.filter(country_id__in=countries)
    if p.budget_usd_month:
        qs = qs.filter(Q(coverage="full") | Q(country__monthly_cost_usd__isnull=True)
                       | Q(country__monthly_cost_usd__lte=p.budget_usd_month))
    full_first = Case(When(coverage="full", then=Value(0)), default=Value(1), output_field=IntegerField())
    return qs.order_by(full_first, F("next_deadline").asc(nulls_last=True), "name")


LEVEL_UZ = {"bachelor": "bakalavr", "master": "magistratura", "phd": "PhD", "short": "qisqa dastur"}


def score_grant(p: StudentProfile, g: Grant, preferred_iso: set[str] | None = None, today: dt.date | None = None) -> dict:
    """Deterministic fit score 0–100 with human-readable reasons (Uzbek). Unknown data never scores negative."""
    today = today or timezone.localdate()
    pts, reasons, warns = 0, [], []
    cov = {"full": (30, "To'liq qoplaydi"), "partial": (15, "Qisman qoplaydi"), "tuition": (12, "O'qish pulini qoplaydi")}.get(g.coverage)
    if cov:
        pts += cov[0]
        reasons.append(cov[1])
    if p.level and g.levels:
        if p.level in g.levels:
            pts += 15
            reasons.append(f"{LEVEL_UZ.get(p.level, p.level).capitalize()} uchun")
    else:
        pts += 6
    if p.field:
        if g.fields_of_study and p.field in g.fields_of_study:
            pts += 10
            reasons.append("Yo'nalishingiz uchun")
        elif not g.fields_of_study:
            pts += 7
    if g.min_ielts is not None:
        if p.ielts is not None and p.ielts >= g.min_ielts:
            pts += 10
            reasons.append(f"IELTS yetarli ({p.ielts:g} ≥ {g.min_ielts:g})")
        elif p.ielts is None:
            warns.append(f"IELTS {g.min_ielts:g} kerak")
    else:
        pts += 5
    if g.min_gpa is not None and p.gpa is not None and p.gpa >= g.min_gpa:
        pts += 5
    elif g.min_gpa is None:
        pts += 3
    if g.open_to_uzbek:
        pts += 10
        reasons.append("O'zbekistonliklarga ochiq")
    elif g.open_to_uzbek is None:
        pts += 3
    if g.next_deadline:
        days = (g.next_deadline - today).days
        if days < 14:
            pts += 4
            warns.append(f"Muddat juda yaqin: {days} kun")
        elif days <= 200:
            pts += 10
            reasons.append(f"Muddat: {days} kun qoldi")
        else:
            pts += 6
    else:
        pts += 2
    if preferred_iso and g.country_id and g.country.iso2 in preferred_iso:
        pts += 10
        reasons.append("Tanlagan davlatingizda")
    if p.budget_usd_month and g.coverage != "full" and g.country_id and g.country.monthly_cost_usd:
        if g.country.monthly_cost_usd <= p.budget_usd_month:
            pts += 5
            reasons.append("Byudjetingizga mos")
        else:
            warns.append(f"Yashash ~${g.country.monthly_cost_usd:.0f}/oy — byudjetdan yuqori")
    return {"score": min(100, round(pts * 100 / 105)), "reasons": reasons[:4], "warnings": warns[:2]}


def ranked_grants(p: StudentProfile, countries: list[str] | None = None, today: dt.date | None = None) -> list[tuple[Grant, dict]]:
    """Eligible grants (matched_grants rules) ranked by fit score, best first."""
    qs = matched_grants(p, today).select_related("country", "university")
    preferred = {c.upper() for c in countries} if countries is not None else (
        set(p.preferred_countries.values_list("iso2", flat=True)) if p.pk else set())
    if countries:
        qs = qs.filter(country__iso2__in=preferred)
    scored = [(g, score_grant(p, g, preferred, today)) for g in qs]
    far = dt.date(9999, 1, 1)
    scored.sort(key=lambda x: (-x[1]["score"], x[0].next_deadline or far))
    return scored


def create_plan(p: StudentProfile, grant: Grant, today: dt.date | None = None) -> Plan:
    """LLM-written realistic plan (honest about this cycle); deterministic template if the LLM fails."""
    from . import planner

    today = today or timezone.localdate()
    try:
        data, tokens = planner.build_llm_plan(p, grant, today)
    except Exception as e:  # LLM down / bad JSON / too few steps → template
        log.warning("LLM plan failed for grant %s: %s", grant.pk, e)
        return _template_plan(p, grant, today)
    if p.pk:
        from apps.qa.limits import record_tokens

        record_tokens(p.pk, tokens)
    with transaction.atomic():
        plan, _ = Plan.objects.update_or_create(profile=p, grant=grant, defaults={
            "deadline": data["target_deadline"], "feasible": data["feasible"], "assessment": data["assessment"],
            "generated_by": "llm"})
        plan.steps.all().delete()
        PlanStep.objects.bulk_create([
            PlanStep(plan=plan, key=f"s{i}", title=s["title"], description=s["description"], due_date=s["due_date"],
                     hours=s["hours"], coins=min(30, 5 + s["hours"] // 2)) for i, s in enumerate(data["steps"])])
    return plan


@transaction.atomic
def _template_plan(p: StudentProfile, grant: Grant, today: dt.date) -> Plan:
    """Backward plan from the grant deadline. Steps already in the past are dropped; IELTS is skipped
    when the student's score already meets the grant's minimum."""
    deadline = grant.next_deadline or grant.compute_next_deadline(today)
    if deadline is None:
        raise ValueError("Grant muddati hali aniqlanmagan")
    plan, _ = Plan.objects.update_or_create(profile=p, grant=grant, defaults={
        "deadline": deadline, "feasible": None, "assessment": "", "generated_by": "template"})
    plan.steps.all().delete()
    for key, title, days in settings.PLAN_TEMPLATE:
        if key == "ielts" and p.ielts is not None and (grant.min_ielts is None or p.ielts >= grant.min_ielts):
            continue
        due = deadline - dt.timedelta(days=days)
        if due < today:
            due = today  # late start: everything due now, still listed
        PlanStep.objects.create(plan=plan, key=key, title=title, due_date=due)
    return plan


@transaction.atomic
def set_step_done(p: StudentProfile, step_id: int, done: bool = True) -> tuple[PlanStep | None, int]:
    """Mark a step done/undone and move coins (on time: full, late: half). Returns (step, coin delta)."""
    step = PlanStep.objects.select_for_update().filter(pk=step_id, plan__profile=p).first()
    if not step or step.done == done:
        return step, 0
    today = timezone.localdate()
    if done:
        delta = step.coins if today <= step.due_date else max(1, step.coins // 2)
        step.done, step.done_at = True, timezone.now()
        reason = f"Vazifa: {step.title[:150]}"
    else:
        earned = CoinTx.objects.filter(profile=p, reason=f"Vazifa: {step.title[:150]}").order_by("-created_at").first()
        delta = -min(earned.amount if earned else step.coins, p.coins)
        step.done, step.done_at = False, None
        reason = f"Bekor qilindi: {step.title[:140]}"
    step.save(update_fields=["done", "done_at"])
    StudentProfile.objects.filter(pk=p.pk).update(coins=F("coins") + delta)
    CoinTx.objects.create(profile=p, amount=delta, reason=reason)
    p.refresh_from_db(fields=["coins"])
    return step, delta


def buy_extra_limit(p: StudentProfile) -> tuple[bool, str]:
    """Spend coins on +1 daily AI limit (once per day)."""
    from apps.qa import limits

    price = settings.COIN_PRICE_EXTRA_LIMIT
    if limits.bonus_today(p.pk):
        return False, "Bugun qo'shimcha limit allaqachon olingan. Ertaga yana olishingiz mumkin."
    with transaction.atomic():
        n = StudentProfile.objects.filter(pk=p.pk, coins__gte=price).update(coins=F("coins") - price)
        if not n:
            return False, f"Coin yetarli emas: {price} 🪙 kerak, sizda {p.coins} 🪙."
        CoinTx.objects.create(profile=p, amount=-price, reason="AI yordamchiga +1 kunlik limit")
    limits.add_bonus(p.pk, settings.CHAT_TOKENS_PER_DAY)
    p.refresh_from_db(fields=["coins"])
    return True, f"✅ Bugungi limitingiz ikki baravar oshdi. Qolgan coin: {p.coins} 🪙"


def next_tasks(p: StudentProfile, today: dt.date | None = None) -> list[PlanStep]:
    """For the daily message: per plan, the earliest unfinished step."""
    out = []
    for plan in p.plans.prefetch_related("steps").select_related("grant__country"):
        step = next((s for s in plan.steps.all() if not s.done), None)
        if step:
            out.append(step)
    return sorted(out, key=lambda s: s.due_date)


def due_reminders(today: dt.date | None = None):
    """Steps due within 3 days (or overdue) that weren't reminded today."""
    today = today or timezone.localdate()
    return (PlanStep.objects.select_related("plan__profile", "plan__grant")
            .filter(done=False, due_date__lte=today + dt.timedelta(days=3))
            .exclude(reminded_at=today))
