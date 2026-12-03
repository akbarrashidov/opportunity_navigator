"""Personal plan written by the LLM: realistic steps from today to the grant deadline, honest about
whether this cycle is still reachable. Dates are validated in code; on any failure we fall back to the
deterministic template (services.create_plan)."""
import datetime as dt
import logging

from django.utils import timezone

from apps.core import llm
from apps.knowledge.services import facts_for

log = logging.getLogger(__name__)

GRANT_KEYS = ["coverage", "amount", "eligible_levels", "eligible_fields", "open_to_uzbek", "min_gpa", "min_ielts",
              "deadline", "required_documents", "selection_process"]
COUNTRY_KEYS = ["language_requirements", "visa_requirements_uz"]

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["feasible", "assessment_uz", "target_deadline", "steps"],
    "properties": {
        "feasible": {"type": "boolean"},
        "assessment_uz": {"type": "string"},
        "target_deadline": {"type": "string", "description": "YYYY-MM-DD: this cycle's deadline, or next cycle's if not feasible"},
        "steps": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["title", "description", "due_date", "hours"],
            "properties": {"title": {"type": "string"}, "description": {"type": "string"},
                           "due_date": {"type": "string"}, "hours": {"type": "integer"}}}},
    },
}

SYSTEM = """Siz xorijda o'qish bo'yicha tajribali maslahatchisiz. Talaba uchun grantga topshirish rejasini tuzasiz.
QOIDALAR:
- Faqat berilgan GRANT FAKTLARI va TALABA PROFILIga tayaning; fakt yo'q bo'lsa umumiy amaliyotdan foydalaning, lekin uni aniq fakt deb ko'rsatmang.
- Realistik muddatlar: IELTS tayyorgarligi (0.5 ball oshirish uchun ~6–8 hafta) + natija ~2 hafta; tavsiya xatlari 2–4 hafta; hujjatlar tarjimasi va apostil 1–3 hafta; motivatsion xat 2–3 hafta; pasport bo'lmasa 2–4 hafta.
- Bugungi sanadan grant muddatigacha yetarli vaqt bo'lmasa — feasible=false qiling va assessment_uz da OCHIQ ayting: nima uchun ulgurilmaydi (qaysi talab, qancha vaqt kerak). Keyin rejani KEYINGI qabul muddatiga (odatda bir yildan keyin) tuzing va target_deadline ni shunga qo'ying.
- Ulgurish mumkin bo'lsa feasible=true; assessment_uz da qisqa baho: eng xavfli joy nima, nimaga e'tibor berish kerak.
- 8–16 ta qadam. Har bir qadam aniq va bajariladigan bo'lsin (masalan «IELTS ga ro'yxatdan o'tish (British Council/IDP, Toshkent)», «2 ta o'qituvchidan tavsiya xati so'rash»), 1–2 hafta ichida bajariladigan hajmda.
- description: 1–3 jumla — nima qilish, qayerda, qanday natija kerak. hours: taxminiy umumiy soat.
- due_date: YYYY-MM-DD, bugundan keyin va target_deadline dan oldin, xronologik tartibda; oxirgi qadam — arizani topshirish.
- Hamma matn o'zbek tilida (lotin)."""


def _facts_text(entity, keys):
    fs = facts_for(entity, include_inherited=False)
    return "\n".join(f"- {k}: {fs[k].value_uz}" for k in keys if k in fs) or "- (ma'lumot yo'q)"


def build_llm_plan(p, grant, today: dt.date | None = None) -> tuple[dict, int]:
    """Returns ({feasible, assessment, target_deadline, steps:[{title, description, due_date, hours}]}, tokens)."""
    today = today or timezone.localdate()
    deadline = grant.next_deadline or grant.compute_next_deadline(today)
    unknown, none = "noma'lum", "yo'q / noma'lum"
    profile = (f"daraja: {p.get_level_display() or '-'}; yo'nalish: {p.get_field_display() or '-'}; "
               f"GPA (5 ballik): {p.gpa or unknown}; IELTS: {p.ielts or none}; "
               f"oylik byudjet: {p.budget_usd_month or '-'} USD")
    user = (f"BUGUN: {today.isoformat()}\nGRANT: {grant} ({grant.country or ''})\n"
            f"GRANT MUDDATI (bazadagi): {deadline.isoformat() if deadline else 'aniqlanmagan'}\n"
            f"GRANT FAKTLARI:\n{_facts_text(grant, GRANT_KEYS)}\n"
            f"DAVLAT FAKTLARI:\n{_facts_text(grant.country, COUNTRY_KEYS) if grant.country else '-'}\n"
            f"TALABA PROFILI: {profile}")
    out, tokens = llm.json_call(SYSTEM, user, SCHEMA, max_tokens=6000, purpose="plan", with_usage=True)

    try:
        target = dt.date.fromisoformat(out["target_deadline"][:10])
    except (ValueError, TypeError):
        target = deadline
    if not target or target <= today:
        target = deadline if deadline and deadline > today else today + dt.timedelta(days=365)
    steps, last = [], today
    for s in out["steps"][:20]:
        try:
            due = dt.date.fromisoformat(str(s["due_date"])[:10])
        except ValueError:
            continue
        due = min(max(due, last, today), target)
        last = due
        steps.append({"title": s["title"].strip()[:255], "description": s["description"].strip()[:1500],
                      "due_date": due, "hours": max(1, min(int(s.get("hours") or 1), 300))})
    if len(steps) < 3:
        raise ValueError("LLM plan has too few valid steps")
    return {"feasible": bool(out["feasible"]), "assessment": out["assessment_uz"].strip()[:3000],
            "target_deadline": target, "steps": steps}, tokens
