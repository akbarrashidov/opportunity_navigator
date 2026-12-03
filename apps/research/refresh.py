"""TTL refresh without agents.

For each approved fact past its TTL, re-fetch every SourceMap URL with plain HTTP:
  - section/page hash unchanged, or quote still verbatim on the page → just re-stamp verified_at
  - page changed and quote gone → one LLM extraction over the new section text (no web tools);
    its quote is evidence-checked against the page we fetched
  - page gone (HTTP error twice) or the value is no longer on the page → source lost
If every source of a fact is lost, the fact goes stale and an agent re-researches that attribute only.
"""
import logging
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from apps.core import llm
from apps.knowledge.models import AttributeSchema, EntityType, Fact, FactRevision, FactStatus, SourceMap
from apps.knowledge.services import sync_entity_from_fact

from . import evidence
from .agent import value_signature

log = logging.getLogger(__name__)

EXTRACT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["present", "value_text", "value_uz", "number_min", "number_max", "unit", "currency", "date",
                 "items", "boolean", "quote"],
    "properties": {
        "present": {"type": "boolean"},
        "value_text": {"type": "string"},
        "value_uz": {"type": "string"},
        "number_min": {"type": ["number", "null"]},
        "number_max": {"type": ["number", "null"]},
        "unit": {"type": ["string", "null"]},
        "currency": {"type": ["string", "null"]},
        "date": {"type": ["string", "null"]},
        "items": {"type": ["array", "null"], "items": {"type": "string"}},
        "boolean": {"type": ["boolean", "null"]},
        "quote": {"type": "string"},
    },
}
EXTRACT_SYSTEM = (
    "You re-check one fact against the current text of its source page. If the page still states the attribute, "
    "return present=true, the current value (value_text in English, value_uz in Uzbek Latin script, structured "
    "fields where applicable) and a quote copied verbatim from the page text. If it no longer states it, "
    "return present=false with empty strings and nulls. Never use outside knowledge."
)


def expired_facts(now=None):
    now = now or timezone.now()
    q = Q()
    for et in EntityType.values:
        schema = AttributeSchema.active(et)
        if not schema:
            continue
        for a in schema.attributes:
            q |= Q(content_type__model=et, attribute=a["key"], verified_at__lt=now - timedelta(days=a.get("ttl_days", 180)))
    if not q:
        return Fact.objects.none()
    return Fact.objects.filter(q, status=FactStatus.APPROVED).select_related("content_type")


def _section_text(page: evidence.Page, heading: str) -> str:
    if heading:
        for h, t in page.sections:
            if h == heading:
                return t
    return page.text


def _extract(fact: Fact, attr_def: dict, text: str) -> dict | None:
    user = (f"Attribute: {fact.attribute} — {attr_def.get('description', '')}\n"
            f"Previous value: {fact.value_uz}\nPrevious quote: {fact.quote}\n\nCurrent page text:\n{text[:60_000]}")
    try:
        return llm.json_call(EXTRACT_SYSTEM, user, EXTRACT_SCHEMA, effort="low", purpose="refresh")
    except Exception:
        log.exception("refresh extraction failed for fact %s", fact.pk)
        return None


def refresh_fact(fact: Fact) -> str:
    """Returns: unchanged | updated | lost | no_sources."""
    maps = list(SourceMap.objects.filter(content_type=fact.content_type, object_id=fact.object_id, attribute=fact.attribute))
    if not maps:
        return "no_sources"
    attr_def = fact.schema_attr() or {"key": fact.attribute, "critical": False}
    now, alive, new_value = timezone.now(), 0, None

    for sm in maps:
        page = evidence.fetch_page(sm.url, max_age=None)
        sm.last_checked_at, sm.last_http_status = now, page.status_code
        if not page.ok:
            sm.failures += 1
            sm.save()
            if sm.failures < 2:
                alive += 1  # transient failure: give it another chance next run
            continue
        sm.failures = 0
        section_now = _section_text(page, sm.section)
        section_hash = evidence.sha(evidence.normalize(section_now))
        found, heading, sh = evidence.find_quote(page, sm.quote) if sm.quote else (False, "", "")
        if section_hash == sm.section_hash or page.page_hash == sm.page_hash or found:
            if found:
                sm.section, sm.section_hash = heading or sm.section, sh or section_hash
            sm.page_hash = page.page_hash
            sm.save()
            alive += 1
            continue
        # Changed page, quote gone: one LLM pass over the new section (or whole page if the section vanished).
        out = _extract(fact, attr_def, section_now)
        if out and out["present"]:
            ok, heading, sh = evidence.find_quote(page, out["quote"])
            if ok:
                value = {k: out[k] for k in EXTRACT_SCHEMA["required"] if k not in ("present", "value_uz", "quote")}
                sm.quote, sm.section, sm.section_hash = out["quote"], heading, sh
                sm.page_hash, sm.last_changed_at = page.page_hash, now
                sm.save()
                alive += 1
                if value_signature(value) != value_signature(fact.value or {}):
                    new_value = (value, out["value_uz"], sm)
                continue
        sm.failures = 2  # restructured: treat as lost
        sm.save()

    if alive == 0:
        fact.status = FactStatus.STALE
        fact.moderation_note = "Barcha manbalar yo'qolgan yoki qayta tuzilgan; agent qayta ishga tushirildi"
        fact.save(update_fields=["status", "moderation_note", "updated_at"])
        sync_entity_from_fact(fact)
        return "lost"

    if new_value:
        value, value_uz, sm = new_value
        FactRevision.objects.create(fact=fact, value=fact.value, value_uz=fact.value_uz, source_url=fact.source_url,
                                    quote=fact.quote, status=fact.status, reason="refresh:changed")
        fact.value, fact.value_uz, fact.source_url, fact.quote = value, value_uz, sm.url, sm.quote
        fact.embedding = None
        if attr_def.get("critical"):
            # A single re-read page is not enough for money/visa/work facts: moderator confirms.
            fact.status = FactStatus.PENDING
            fact.moderation_note = "Yangilashda qiymat o'zgardi (bitta manba) — tekshiring"
        fact.verified_at = now
        fact.save()
        sync_entity_from_fact(fact)
        return "updated"

    fact.verified_at = now
    fact.save(update_fields=["verified_at", "updated_at"])
    return "unchanged"


def mark_unverified_stale(grace_days=14):
    """Approved facts that stayed past TTL + grace (refresh kept failing) become stale."""
    n = 0
    for f in expired_facts(timezone.now() - timedelta(days=grace_days)):
        f.status = FactStatus.STALE
        f.save(update_fields=["status", "updated_at"])
        sync_entity_from_fact(f)
        n += 1
    return n
