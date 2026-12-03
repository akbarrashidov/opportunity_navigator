"""Chat agent for the bot: the LLM answers by calling read-only DB tools (grants, universities, countries,
facts, the student's profile) instead of getting a fixed pre-retrieved context. It may only state what the
tools returned and cites facts as [F<id>]. Short per-chat history is kept in Redis.
"""
import json
import logging
import re

from django.core.cache import cache
from django.db.models import F, Q
from django.utils import timezone

from apps.core import llm
from apps.knowledge.models import (FIELD_KEYS, AttributeSchema, Country, Fact, FactStatus, Grant, Level, University,
                                   ct_for)
from apps.knowledge.services import SHOWN_STATUSES, facts_for

log = logging.getLogger(__name__)
MAX_TURNS = 8
HISTORY = 6          # messages kept per chat (user + assistant)
TOOL_RESULT_CHARS = 8000
HISTORY_TTL = 3 * 3600
SHORT = 260


def fn(name, description, props, required=()):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": props, "required": list(required)}}}


TOOLS = [
    fn("list_countries", "All countries in the database with monthly living cost (USD) and number of universities/grants.", {}),
    fn("search_grants",
       "Search scholarships/grants. Returns id, name, country, coverage (full/partial/tuition), levels, min IELTS, "
       "next deadline, amount. Excludes grants closed to Uzbek citizens. Call get_facts(grant, id) for details.",
       {"country_iso2": {"type": "string", "description": "e.g. DE, KR; omit for all countries"},
        "level": {"type": "string", "enum": [k for k, _ in Level.choices]},
        "field": {"type": "string", "enum": FIELD_KEYS},
        "coverage": {"type": "string", "enum": ["full", "partial", "tuition"]},
        "max_ielts": {"type": "number", "description": "student's IELTS; grants requiring more are excluded"},
        "text": {"type": "string", "description": "words in the grant name/provider"},
        "limit": {"type": "integer", "description": "default 25"}}),
    fn("search_universities",
       "Search universities. Returns id, name, city, country and a short tuition note. Call get_facts(university, id) for details.",
       {"country_iso2": {"type": "string"}, "text": {"type": "string", "description": "words in the name or city"},
        "limit": {"type": "integer", "description": "default 30"}}),
    fn("find", "Find countries/universities/grants by (partial) name in any language, e.g. 'TUM', 'Chevening', 'Koreya'.",
       {"query": {"type": "string"}}, ["query"]),
    fn("get_facts", "All verified facts of one entity (value in Uzbek, status, fact id for citation).",
       {"entity_type": {"type": "string", "enum": ["country", "university", "grant"]},
        "id": {"type": ["integer", "string"], "description": "numeric id; for countries the ISO2 code (e.g. DE) also works"},
        "attributes": {"type": "array", "items": {"type": "string"}, "description": "optional subset of attribute keys"}},
       ["entity_type", "id"]),
    fn("compare_countries", "One attribute (or several) side by side for several countries.",
       {"iso2": {"type": "array", "items": {"type": "string"}},
        "attributes": {"type": "array", "items": {"type": "string"}}}, ["iso2", "attributes"]),
    fn("my_profile", "The student's saved profile (level, field, GPA, IELTS, budget, countries) and grants matching it.", {}),
]


class Ctx:
    def __init__(self, chat_id, profile=None):
        self.chat_id = chat_id
        self.profile = profile  # web: unsaved profile dict from the browser
        self.fact_ids: set[int] = set()

    def fact(self, f: Fact, short=False) -> dict:
        self.fact_ids.add(f.pk)
        d = {"fact_id": f"F{f.pk}", "attribute": f.attribute, "value_uz": f.value_uz[:SHORT] if short else f.value_uz}
        if f.status == FactStatus.PENDING:
            d["status"] = "moderator tekshiruvida"
        return d


def _facts_map(entities, keys):
    """{entity_pk: {key: Fact}} for one entity type, own facts only, shown statuses."""
    if not entities:
        return {}
    ct = ct_for(entities[0])
    out = {}
    for f in Fact.objects.filter(content_type=ct, object_id__in=[e.pk for e in entities], attribute__in=keys,
                                 status__in=SHOWN_STATUSES):
        out.setdefault(f.object_id, {})[f.attribute] = f
    return out


def t_list_countries(ctx, **_):
    return [{"iso2": c.iso2, "name": str(c), "monthly_cost_usd": c.monthly_cost_usd,
             "universities": c.universities.count(), "grants": c.grants.exclude(open_to_uzbek=False).count()}
            for c in Country.objects.order_by("name_uz")]


def t_search_grants(ctx, country_iso2=None, level=None, field=None, coverage=None, max_ielts=None, text=None, limit=25, **_):
    qs = Grant.objects.select_related("country", "university").exclude(open_to_uzbek=False)
    if country_iso2:
        qs = qs.filter(country__iso2__iexact=country_iso2)
    if level:
        qs = qs.filter(Q(levels=[]) | Q(levels__contains=[level]))
    if field:
        qs = qs.filter(Q(fields_of_study=[]) | Q(fields_of_study__contains=[field]))
    if coverage:
        qs = qs.filter(coverage=coverage)
    if max_ielts:
        qs = qs.filter(Q(min_ielts__isnull=True) | Q(min_ielts__lte=max_ielts))
    if text:
        for w in text.split():
            qs = qs.filter(Q(name__icontains=w) | Q(name_uz__icontains=w) | Q(provider__icontains=w))
    grants = list(qs.order_by(F("next_deadline").asc(nulls_last=True), "name")[:min(int(limit or 25), 40)])
    fm = _facts_map(grants, ["amount"])
    out = []
    for g in grants:
        d = {"id": g.pk, "name": str(g), "country": g.country.iso2 if g.country else None,
             "university": str(g.university) if g.university else None, "coverage": g.coverage or None,
             "levels": g.levels, "min_ielts": float(g.min_ielts) if g.min_ielts else None,
             "next_deadline": g.next_deadline.isoformat() if g.next_deadline else None,
             "open_to_uzbek": g.open_to_uzbek}
        if (a := fm.get(g.pk, {}).get("amount")):
            d["amount"] = ctx.fact(a, short=True)
        out.append(d)
    return {"count": qs.count(), "grants": out}


def t_search_universities(ctx, country_iso2=None, text=None, limit=30, **_):
    qs = University.objects.select_related("country", "city")
    if country_iso2:
        qs = qs.filter(country__iso2__iexact=country_iso2)
    if text:
        for w in text.split():
            qs = qs.filter(Q(name__icontains=w) | Q(name_uz__icontains=w) | Q(city__name__icontains=w))
    unis = list(qs.order_by("name")[:min(int(limit or 30), 60)])
    fm = _facts_map(unis, ["tuition"])
    out = []
    for u in unis:
        d = {"id": u.pk, "name": str(u), "city": u.city.name if u.city else None, "country": u.country.iso2}
        if (t := fm.get(u.pk, {}).get("tuition")):
            d["tuition"] = ctx.fact(t, short=True)
        out.append(d)
    return {"count": qs.count(), "universities": out}


def t_find(ctx, query="", **_):
    from .services import _mentioned_entities

    hits = _mentioned_entities(query, limit=10)
    q = query.strip()
    if q:
        for model in (Country, University, Grant):
            for e in model.objects.filter(Q(name__icontains=q) | Q(name_uz__icontains=q))[:5]:
                if e not in hits:
                    hits.append(e)
    return [{"entity_type": e.ENTITY_TYPE, "id": e.pk, "name": str(e),
             "country": getattr(getattr(e, "country", None), "iso2", None) if e.ENTITY_TYPE != "country" else e.iso2}
            for e in hits[:15]]


def t_get_facts(ctx, entity_type="", id=0, attributes=None, **_):
    model = {"country": Country, "university": University, "grant": Grant}.get(entity_type)
    e = None
    if model is Country and not str(id).isdigit():
        e = Country.objects.filter(iso2__iexact=str(id)).first()  # agents often pass "DE"
    elif model and str(id).isdigit():
        e = model.objects.filter(pk=int(id)).first()
    if not e:
        return {"error": "not found"}
    schema = AttributeSchema.active(entity_type)
    labels = {a["key"]: a["label_uz"] for a in schema.attributes} if schema else {}
    facts = facts_for(e, include_inherited=False)
    rows = [dict(ctx.fact(f), label=labels.get(k, k)) for k, f in facts.items() if not attributes or k in attributes]
    missing = [labels[k] for k in labels if k not in facts and (not attributes or k in attributes)]
    out = {"entity": str(e), "facts": rows, "not_in_database": missing}
    if entity_type != "country":
        out["country"] = e.country.iso2 if getattr(e, "country", None) else None
    if entity_type == "grant" and e.university_id:
        out["university"] = {"id": e.university_id, "name": str(e.university)}
    return out


def t_compare_countries(ctx, iso2=(), attributes=(), **_):
    cs = list(Country.objects.filter(iso2__in=[i.upper() for i in iso2]))
    fm = _facts_map(cs, list(attributes))
    return [{"country": c.iso2, "name": str(c), "facts": [ctx.fact(f) for f in fm.get(c.pk, {}).values()]} for c in cs]


def t_my_profile(ctx, **_):
    from apps.students.models import StudentProfile
    from apps.students.services import ranked_grants

    countries = None
    if ctx.profile:
        from apps.knowledge.api import _profile_from

        p = _profile_from(ctx.profile)
        countries = [str(c).upper() for c in ctx.profile.get("countries") or []]
    else:
        p = StudentProfile.objects.filter(chat_id=ctx.chat_id).first() if isinstance(ctx.chat_id, int) else None
        if not p or not p.onboarded:
            return {"profile": None, "note": "Profil to'ldirilmagan (botda «👤 Profil», saytda «Profil» tugmasi)."}
        countries = [c.iso2 for c in p.preferred_countries.all()]
    ranked = ranked_grants(p, countries if ctx.profile else None)[:15]
    return {"profile": {"level": p.level, "field": p.field, "gpa": float(p.gpa) if p.gpa else None,
                        "ielts": float(p.ielts) if p.ielts else None, "budget_usd_month": p.budget_usd_month,
                        "countries": countries},
            "matched_grants_best_first": [
                {"id": g.pk, "name": str(g), "country": g.country.iso2 if g.country else None,
                 "coverage": g.coverage or None, "fit_score": m["score"], "why": m["reasons"], "warnings": m["warnings"],
                 "next_deadline": g.next_deadline.isoformat() if g.next_deadline else None} for g, m in ranked]}


IMPL = {"list_countries": t_list_countries, "search_grants": t_search_grants, "search_universities": t_search_universities,
        "find": t_find, "get_facts": t_get_facts, "compare_countries": t_compare_countries, "my_profile": t_my_profile}


def _system() -> str:
    keys = []
    for et in ("country", "university", "grant"):
        s = AttributeSchema.active(et)
        if s:
            keys.append(f"{et}: " + ", ".join(a["key"] for a in s.attributes))
    return (
        "Siz Opportunity Navigator yordamchisisiz: O'zbekistonlik talabalarga xorijda o'qish, grantlar va "
        "universitetlar bo'yicha maslahat berasiz. Bugun: " + timezone.localdate().isoformat() + ".\n"
        "Bazada 15 davlat, ~300 universitet, ~140 grant bor. Har bir savolda AVVAL vositalar (tools) bilan bazadan "
        "qidiring — umumiy savollarda ham (masalan «eng yaxshi stipendiyalar»: search_grants(coverage=full), "
        "list_countries, get_facts). Talabaga moslash uchun my_profile'dan foydalaning.\n"
        "QOIDALAR:\n"
        "- Faqat SHU savolda vositalar qaytargan ma'lumotga tayaning; o'z bilimingizdan yoki oldingi javoblardan "
        "raqam, muddat, talab qo'shmang. Davomiy savolda ham kerakli grant/universitet faktlarini qayta oling (get_facts).\n"
        "- Talab (IELTS, GPA, til) haqida faqat faktda yozilgan bo'lsa ayting; yozilmagan bo'lsa «bazada ko'rsatilmagan» deng.\n"
        "- Har bir aniq da'vodan keyin manbani [F123] ko'rinishida yozing (fact_id).\n"
        "- «moderator tekshiruvida» belgili faktlarni ishlating, lekin «(moderator tekshiruvida)» deb eslating.\n"
        "- Bazada yo'q narsani to'qimang — «bazada hali yo'q» deng.\n"
        "- Javob o'zbek tilida (lotin), aniq, tuzilgan; ro'yxatlar uchun «- » dan foydalaning; 1500 belgidan oshirmang.\n"
        "- Muddati o'tgan sanalarni keyingi yil uchun taxmin qilmang; faktdagi izohni ayting.\n"
        "Atribut kalitlari: " + " | ".join(keys)
    )


def _hist_key(chat_id):
    return f"qa:hist:{chat_id}"


def run(question: str, chat_id=None, profile=None):
    """Returns (answer_text, cited Fact list)."""
    history = cache.get(_hist_key(chat_id), []) if chat_id else []
    messages = [{"role": "system", "content": _system()}, *history, {"role": "user", "content": question}]
    ctx = Ctx(chat_id, profile)
    text = ""
    used = 0
    for turn in range(MAX_TURNS):
        tools = TOOLS if turn < MAX_TURNS - 1 else None  # last turn: force a final answer
        extra = {"temperature": 0.2}
        if turn == 0 and tools:
            extra["tool_choice"] = "required"  # always look in the DB first, even for follow-up questions
        data = llm.chat(messages, tools=tools, max_tokens=4000, purpose="qa_agent", extra=extra)
        u = data.get("usage") or {}
        used += (u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0)
        msg = data["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        if not calls:
            text = (msg.get("content") or "").strip()
            break
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"].get("arguments") or "{}") or {}
                result = IMPL[name](ctx, **args) if name in IMPL else {"error": f"unknown tool {name}"}
            except Exception as e:  # tool errors go back to the model, not to the user
                log.warning("qa tool %s failed: %s", name, e)
                result = {"error": str(e)[:300]}
            content = json.dumps(result, ensure_ascii=False, default=str)
            if len(content) > TOOL_RESULT_CHARS:
                content = content[:TOOL_RESULT_CHARS] + "…(qisqartirildi)"
            messages.append({"role": "tool", "tool_call_id": c.get("id", name), "content": content})
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip() or \
        "Kechirasiz, javob tayyorlay olmadim. Savolni boshqacharoq berib ko'ring."
    refs = re.findall(r"F(\d+)", " ".join(re.findall(r"\[([^\]]*)\]", text)))  # [F1], [F1, F2], [F1][F2]
    cited = [int(i) for i in dict.fromkeys(refs) if int(i) in ctx.fact_ids]
    facts = sorted(Fact.objects.filter(pk__in=cited), key=lambda f: cited.index(f.pk))
    if chat_id:
        cache.set(_hist_key(chat_id), (history + [{"role": "user", "content": question},
                                                  {"role": "assistant", "content": text}])[-HISTORY:], HISTORY_TTL)
    return text, facts, used


def reset(chat_id):
    cache.delete(_hist_key(chat_id))
