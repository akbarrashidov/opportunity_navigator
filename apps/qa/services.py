"""Q&A over stored facts only (RAG + semantic cache), with on-demand research for gaps."""
import logging
import re
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from pgvector.django import CosineDistance

from apps.core import llm
from apps.knowledge.models import ENTITY_MODELS, AttributeSchema, Country, EntityType, Fact, FactStatus, Grant, University, ct_for
from apps.knowledge.services import SHOWN_STATUSES, facts_for
from apps.research.models import JobReason

from . import embeddings
from .models import QACache
from .tasks import fact_text

log = logging.getLogger(__name__)
_WORD = re.compile(r"[\w'ʻʼ‘’-]{3,}", re.U)


def _norm_q(q: str) -> str:
    return " ".join(_WORD.findall(q.casefold()))[:500]


# --------------------------------------------------------------------------- retrieval
_STOP = {
    "university", "universiteti", "universitet", "universitetlar", "of", "the", "and", "in", "for", "at", "de", "di",
    "du", "la", "del", "der", "und", "institute", "instituti", "institut", "davlat", "state", "national", "milliy",
    "scholarship", "scholarships", "stipendiya", "stipendiyasi", "stipendiyalari", "grant", "granti", "grantlari",
    "programme", "program", "dasturi", "xalqaro", "international", "students", "talabalar", "uchun", "va", "college",
    "school", "maktabi", "fellowship", "government", "hukumati", "foundation", "fondi", "technology", "sciences",
}


def _variants(e) -> list[tuple[set[str], set[str]]]:
    """Name variants → (distinctive tokens, abbreviations). '(TUM)' style parts become abbreviations."""
    out = []
    for raw in {e.name, e.name_uz or ""} - {""}:
        abbrs = {a.casefold() for a in re.findall(r"\(([A-Za-z]{2,8})\)", raw)}
        abbrs |= {w.casefold() for w in re.findall(r"\b[A-Z]{3,8}\b", raw)}
        base = re.sub(r"\([^)]*\)", " ", raw).casefold()
        toks = {t for t in _WORD.findall(base) if t not in _STOP and len(t) >= 3}
        out.append((toks, abbrs))
    return out


def _tok_hit(tok: str, words: set[str]) -> bool:
    # Uzbek attaches suffixes (Germaniya-da, universitet-ida): compare on a stem prefix.
    stem = tok if len(tok) <= 4 else tok[:max(4, len(tok) - 2)]
    return any(w == tok or w.startswith(stem) for w in words)


def _mentioned_entities(question: str, limit=8):
    words = set(_WORD.findall(question.casefold())) | set(re.findall(r"\w{2,}", question.casefold()))
    scored = []
    for model in (Country, University, Grant):
        for e in model.objects.all().only("id", "name", "name_uz"):
            best = 0.0
            for toks, abbrs in _variants(e):
                if abbrs & words:
                    best = max(best, 2.0)
                if toks:
                    hit = sum(_tok_hit(t, words) for t in toks)
                    need = 1 if model is Country else max(1, -(-len(toks) * 6 // 10))  # ≥60 % of distinctive tokens
                    if hit >= need:
                        best = max(best, hit + hit / len(toks))
            if best:
                scored.append((best, e))
    scored.sort(key=lambda x: -x[0])
    return [e for _, e in scored[:limit]]


def retrieve(question: str, qvec=None, k=25) -> list[Fact]:
    facts: dict[int, Fact] = {}
    for e in _mentioned_entities(question):
        for f in facts_for(e).values():
            facts[f.pk] = f
    if qvec is not None:
        qs = (Fact.objects.filter(status__in=SHOWN_STATUSES, embedding__isnull=False)
              .order_by(CosineDistance("embedding", qvec))[:k])
        for f in qs:
            facts.setdefault(f.pk, f)
    return list(facts.values())[:60]


# --------------------------------------------------------------------------- cache
def _cache_lookup(question: str, qvec):
    since = timezone.now() - timedelta(days=30)
    qs = QACache.objects.filter(created_at__gte=since)
    if qvec is not None:
        hit = (qs.filter(embedding__isnull=False).annotate(d=CosineDistance("embedding", qvec))
               .filter(d__lte=settings.QA_CACHE_MAX_DISTANCE).order_by("d").first())
    else:
        hit = qs.filter(question_norm=_norm_q(question)).order_by("-created_at").first()
    if not hit:
        return None
    # Valid only while every fact it used is still approved and unchanged since the answer was made.
    live = Fact.objects.filter(pk__in=hit.fact_ids, status__in=SHOWN_STATUSES, updated_at__lte=hit.created_at).count()
    if live != len(hit.fact_ids):
        hit.delete()
        return None
    QACache.objects.filter(pk=hit.pk).update(hits=hit.hits + 1)
    return hit


# --------------------------------------------------------------------------- answering
def _system_prompt() -> str:
    keys = []
    for et in (EntityType.COUNTRY, EntityType.UNIVERSITY, EntityType.GRANT):
        s = AttributeSchema.active(et)
        if s:
            keys.append(f"{et}: " + ", ".join(f"{a['key']} ({a['label_uz']})" for a in s.attributes))
    return (
        "Siz Opportunity Navigator yordamchisisiz: O'zbekistonlik talabalarga xorijda o'qish bo'yicha javob berasiz.\n"
        "QOIDALAR: faqat berilgan FAKTLAR asosida javob bering, o'z bilimingizdan hech narsa qo'shmang. Javob o'zbek "
        "tilida (lotin), qisqa va aniq. Har bir da'vodan keyin manba raqamini [F<id>] ko'rinishida yozing. Agar "
        "faktlar savolga to'liq javob bermasa, borini ayting va yetishmayotgan ma'lumotni `missing` ro'yxatiga "
        "qo'shing (entity_type, entity_name, country_name, country_iso2, attribute_key — faqat quyidagi kalitlardan).\n"
        "\"MODERATOR TEKSHIRUVIDA\" belgili faktlar manbasi tekshirilgan, lekin hali kam mustaqil saytda tasdiqlangan: "
        "ulardan foydalaning, lekin javobda \"(rasmiy saytda, moderator tekshiruvida)\" deb qisqa eslatib o'ting.\n"
        "Atribut kalitlari:\n" + "\n".join(keys)
    )


ANSWER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer_uz", "used_fact_ids", "sufficient", "missing"],
    "properties": {
        "answer_uz": {"type": "string"},
        "used_fact_ids": {"type": "array", "items": {"type": "integer"}},
        "sufficient": {"type": "boolean"},
        "missing": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["entity_type", "entity_name", "country_name", "country_iso2", "attribute_key"],
                "properties": {
                    "entity_type": {"type": "string", "enum": ["country", "university", "grant"]},
                    "entity_name": {"type": "string"},
                    "country_name": {"type": ["string", "null"]},
                    "country_iso2": {"type": ["string", "null"]},
                    "attribute_key": {"type": "string"},
                },
            },
        },
    },
}


@dataclass
class Answer:
    text: str
    facts: list = field(default_factory=list)
    researching: list = field(default_factory=list)  # human-readable "entity · attribute" being researched
    cached: bool = False
    tokens: int = 0


def answer(question: str, chat_id: int | None = None) -> Answer:
    if settings.CHATBOT_LLM_URL:
        # Tool-using chat agent over the DB (with per-chat history); no fixed pre-retrieved context.
        from . import agent

        text, facts, tokens = agent.run(question, chat_id)
        return Answer(text, facts, tokens=tokens)
    qvec = embeddings.embed([question], "query")[0] if embeddings.enabled() else None
    hit = _cache_lookup(question, qvec)
    if hit:
        return Answer(hit.answer, list(Fact.objects.filter(pk__in=hit.fact_ids)), cached=True)

    facts = retrieve(question, qvec)
    ctx = "\n".join(f"[F{f.pk}] {fact_text(f)} (tekshirilgan: {f.verified_at:%Y-%m-%d}"
                    f"{'; MODERATOR TEKSHIRUVIDA' if f.status == FactStatus.PENDING else ''})" for f in facts) or "(fakt yo'q)"
    out = llm.json_call(_system_prompt(), f"FAKTLAR:\n{ctx}\n\nSAVOL: {question}", ANSWER_SCHEMA, effort="low", purpose="qa")
    by_id = {f.pk: f for f in facts}
    used = [by_id[i] for i in out["used_fact_ids"] if i in by_id]

    researching = []
    from apps.core.llm import BudgetExceeded

    for m in out["missing"][:3]:
        try:
            label = request_research(m, chat_id, question)
        except BudgetExceeded:
            log.warning("on-demand research skipped: budget exhausted")
            break
        if label:
            researching.append(label)
    if out["sufficient"] and used and not researching:
        QACache.objects.create(question=question, question_norm=_norm_q(question), embedding=qvec,
                               answer=out["answer_uz"], fact_ids=[f.pk for f in used])
    return Answer(out["answer_uz"], used, researching)


# --------------------------------------------------------------------------- on-demand research
def _find_country(name, iso2):
    if iso2:
        c = Country.objects.filter(iso2__iexact=iso2).first()
        if c:
            return c
    if name:
        return Country.objects.filter(Q(name__iexact=name) | Q(name_uz__iexact=name)).first()
    return None


def request_research(m: dict, chat_id: int | None, question: str) -> str | None:
    """Resolve/create the entity, then enqueue research for the attribute (subscribing the user)."""
    from apps.research.tasks import enqueue_research

    et, key = m["entity_type"], m["attribute_key"]
    schema = AttributeSchema.active(et)
    if not schema or not schema.attr(key):
        return None
    created = False
    country = _find_country(m.get("country_name") or (m["entity_name"] if et == "country" else None), m.get("country_iso2"))
    if et == "country":
        entity = country
        if entity is None and m.get("country_iso2") and len(m["country_iso2"]) == 2:
            entity = Country.objects.create(iso2=m["country_iso2"].upper(), name=m["entity_name"][:255], languages=[])
            created = True
    else:
        if country is None:
            return None  # universities/grants must hang off a known country
        model = ENTITY_MODELS[et]
        entity = model.objects.filter(country=country).filter(Q(name__iexact=m["entity_name"]) | Q(name_uz__iexact=m["entity_name"])).first()
        if entity is None:
            entity = model.objects.create(country=country, name=m["entity_name"][:255])
            created = True
    if entity is None:
        return None
    if created:
        # New entity: research all its attributes in one job (the post_save hook will reuse this job).
        job = enqueue_research(et, entity.pk, None, reason=JobReason.ON_DEMAND, subscriber_chat_id=chat_id, question=question)
        return f"{entity} · {schema.attr(key)['label_uz']}" if job else None

    existing = Fact.objects.filter(content_type=ct_for(entity), object_id=entity.pk, attribute=key).first()
    if existing and existing.status == FactStatus.NOT_FOUND and existing.verified_at and \
            existing.verified_at > timezone.now() - timedelta(days=30):
        return None  # researched recently and genuinely not found; don't loop
    if existing and existing.status in (FactStatus.APPROVED, FactStatus.CONFLICT, FactStatus.PENDING):
        return None  # exists (or awaits moderation)
    job = enqueue_research(et, entity.pk, [key], reason=JobReason.ON_DEMAND, subscriber_chat_id=chat_id, question=question)
    return f"{entity} · {schema.attr(key)['label_uz']}" if job else None
