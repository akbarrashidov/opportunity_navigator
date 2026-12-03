"""Merge independent agents' verified candidates into Facts.

Per attribute:
  no verified candidate                    → not_found (never guessed)
  values fall into >1 cluster              → conflict (Django admin queue, alternatives kept)
  one cluster with enough independent
  sources (and ≥2 agents for critical)     → approved
  otherwise                                → pending (low-confidence queue)
Numbers/dates/booleans/enums are clustered deterministically; free text and lists by an LLM judge.
"""
import logging
from collections import defaultdict

from django.db import transaction
from django.utils import timezone

from apps.core import llm
from apps.knowledge.models import AttributeSchema, Fact, FactEvidence, FactRevision, FactStatus, SourceMap
from apps.knowledge.services import sync_entity_from_fact

from .models import Candidate, JobReason, ResearchJob

log = logging.getLogger(__name__)
NUM_TOLERANCE = 0.15


def _num_range(v):
    lo, hi = v.get("number_min"), v.get("number_max")
    lo = hi if lo is None else lo
    hi = lo if hi is None else hi
    return lo, hi


def _same_number(a, b):
    if (a.get("currency") or "").upper() != (b.get("currency") or "").upper():
        return False
    (alo, ahi), (blo, bhi) = _num_range(a), _num_range(b)
    if alo is None or blo is None:
        return False
    if alo <= bhi and blo <= ahi:  # ranges overlap
        return True
    scale = max(abs(ahi), abs(bhi), 1e-9)
    return abs(((alo + ahi) / 2) - ((blo + bhi) / 2)) / scale <= NUM_TOLERANCE


def _deterministic_key(value_type, v):
    if value_type == "bool":
        return v.get("boolean")
    if value_type == "date":
        return v.get("date")
    if value_type == "enum":
        return ((v.get("items") or [v.get("value_text", "")])[0] or "").strip().lower()
    return None


def _deterministic(attr_def, cands):
    vt = attr_def.get("value_type", "text")
    if vt in ("money", "number") and all(_num_range(c.value)[0] is not None for c in cands):
        clusters: list[list[Candidate]] = []
        for c in sorted(cands, key=lambda c: -c.confidence):
            for cl in clusters:
                if _same_number(cl[0].value, c.value):
                    cl.append(c)
                    break
            else:
                clusters.append([c])
        return clusters
    if vt in ("bool", "date", "enum"):
        groups = defaultdict(list)
        for c in cands:
            groups[_deterministic_key(vt, c.value)].append(c)
        if None not in groups:
            return list(groups.values())
    return None


def cluster(attr_def: dict, cands: list[Candidate]) -> list[dict]:
    """Return [{"cands": [...], "value_uz": str|None}]. More than one group means a real contradiction."""
    if len(cands) == 1:
        return [{"cands": cands, "value_uz": None}]
    det = _deterministic(attr_def, cands)
    if det is not None and len(det) == 1:
        return [{"cands": det[0], "value_uz": None}]
    # Several distinct values: they may measure different things (min wage vs typical wage) or complement
    # each other — only the judge can tell a contradiction from complementary detail.
    return _llm_cluster(attr_def, cands)


JUDGE_SYSTEM = (
    "Independent researchers extracted statements for ONE attribute of an entity, each backed by a verified quote. "
    "Decide whether they contradict each other.\n"
    "- Complementary statements (different aspects, more detail, subsets, related numbers that measure different "
    "things, e.g. minimum wage vs typical student wage) are NOT contradictions: put them all in ONE group and write "
    "merged_value_uz, a concise Uzbek (Latin script) summary (max ~500 characters) that contains only what the "
    "statements say, keeping each distinct number with its meaning.\n"
    "- Create several groups ONLY for incompatible answers to the same question (e.g. 20 vs 30 hours/week under the "
    "same rule and year; visa required vs not required). Each group gets its own merged_value_uz.\n"
    "- Put statements that do not actually answer this attribute into irrelevant_ids.\n"
    "Every candidate id must appear exactly once (in a group or in irrelevant_ids)."
)
JUDGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["groups", "irrelevant_ids"],
    "properties": {
        "groups": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["candidate_ids", "merged_value_uz"],
                "properties": {"candidate_ids": {"type": "array", "items": {"type": "integer"}},
                               "merged_value_uz": {"type": "string"}},
            },
        },
        "irrelevant_ids": {"type": "array", "items": {"type": "integer"}},
    },
}


def _llm_cluster(attr_def, cands):
    lines = [f"Attribute: {attr_def['key']} — {attr_def['description']}"]
    for c in cands:
        lines.append(f"id={c.id} | {c.value.get('value_text')!r} | uz={c.value_uz!r} | numbers={c.value.get('number_min')}"
                     f"-{c.value.get('number_max')} {c.value.get('currency') or ''} {c.value.get('unit') or ''} | items={c.value.get('items')}")
    try:
        out = llm.json_call(JUDGE_SYSTEM, "\n".join(lines), JUDGE_SCHEMA, effort="medium", purpose="consensus")
    except Exception:
        log.exception("consensus judge failed; treating candidates as a conflict")
        return [{"cands": [c], "value_uz": None} for c in cands]
    by_id = {c.id: c for c in cands}
    used = set(i for i in out.get("irrelevant_ids", []) if i in by_id)
    groups = []
    for g in out["groups"]:
        members = [by_id[i] for i in g["candidate_ids"] if i in by_id and i not in used]
        used.update(c.id for c in members)
        if members:
            groups.append({"cands": members, "value_uz": g["merged_value_uz"]})
    if not groups:  # everything judged irrelevant
        return []
    # Ids the judge forgot join the largest group rather than inventing a conflict.
    leftovers = [c for c in cands if c.id not in used]
    if leftovers:
        max(groups, key=lambda g: len(g["cands"]))["cands"].extend(leftovers)
    return groups


def _summary(cl, n_agents, attr_def):
    agents = {c.run_id for c in cl["cands"]}
    domains = {c.domain for c in cl["cands"]}
    best = max(cl["cands"], key=lambda c: c.confidence)
    mean_conf = sum(c.confidence for c in cl["cands"]) / len(cl["cands"])
    need = attr_def.get("min_sources", 1)
    conf = 0.4 * len(agents) / max(n_agents, 1) + 0.3 * min(1, len(domains) / need) + 0.3 * mean_conf
    return {"agents": agents, "domains": domains, "best": best, "confidence": round(min(conf, 1.0), 3),
            "value_uz": cl["value_uz"] or best.value_uz}


@transaction.atomic
def _write_fact(job, key, status, schema_version, s=None, cands=(), alternatives=()):
    fact, created = Fact.objects.select_for_update().get_or_create(
        content_type=job.content_type, object_id=job.object_id, attribute=key,
        defaults={"schema_version": schema_version, "status": FactStatus.PENDING},
    )
    if not created and fact.status == FactStatus.APPROVED and (status == FactStatus.NOT_FOUND or (s and s["value_uz"] != fact.value_uz)):
        FactRevision.objects.create(fact=fact, value=fact.value, value_uz=fact.value_uz, source_url=fact.source_url,
                                    quote=fact.quote, status=fact.status, reason=f"job#{job.pk}:{job.reason}")
    if status == FactStatus.NOT_FOUND and not created and fact.status == FactStatus.APPROVED and job.reason != JobReason.SCHEMA:
        # Previously approved value, nothing found now: keep it visible but flag it for moderation.
        fact.status = FactStatus.STALE
        fact.moderation_note = f"job#{job.pk}: agentlar qayta topa olmadi"
        fact.save()
        return fact

    fact.status, fact.schema_version, fact.alternatives = status, schema_version, list(alternatives)
    if s:
        b = s["best"]
        fact.value, fact.value_uz = b.value, s["value_uz"]
        fact.source_url, fact.quote, fact.language = b.source_url, b.quote, b.language
        fact.confidence, fact.verified_at = s["confidence"], timezone.now()
        fact.embedding = None  # re-embedded below
    elif status == FactStatus.NOT_FOUND:
        fact.value, fact.value_uz, fact.source_url, fact.quote, fact.confidence = None, "", "", "", 0
        fact.verified_at = timezone.now()
    fact.save()

    if cands:
        fact.evidence.all().delete()
        seen = set()
        for c in cands:
            if c.source_url in seen:
                continue
            seen.add(c.source_url)
            FactEvidence.objects.create(fact=fact, source_url=c.source_url, domain=c.domain, quote=c.quote,
                                        language=c.language, agent_run=c.run)
            SourceMap.objects.update_or_create(
                content_type=job.content_type, object_id=job.object_id, attribute=key, url=c.source_url,
                defaults=dict(section=c.section, quote=c.quote, page_hash=c.page_hash, section_hash=c.section_hash,
                              last_checked_at=timezone.now(), failures=0),
            )
    sync_entity_from_fact(fact)
    return fact


def run_consensus(job: ResearchJob) -> dict:
    schema = AttributeSchema.objects.get(entity_type=job.content_type.model, version=job.schema_version)
    runs = list(job.runs.all())
    n_agents = len(runs)
    # If the budget cut any agent short, "nothing found" is not evidence of absence: leave those keys open.
    truncated = any(r.stop_reason == "budget" for r in runs)
    verified = Candidate.objects.filter(run__job=job, verified=True).select_related("run")
    by_attr = defaultdict(list)
    for c in verified:
        by_attr[c.attribute].append(c)

    counts = defaultdict(int)
    for key in job.attributes:
        attr_def = schema.attr(key)
        if not attr_def:
            continue
        cands = by_attr.get(key, [])
        if not cands:
            if truncated:
                counts["skipped_budget"] += 1
                continue
            _write_fact(job, key, FactStatus.NOT_FOUND, schema.version)
            counts["not_found"] += 1
            continue
        clusters = sorted(cluster(attr_def, cands), key=lambda cl: (-len({c.run_id for c in cl["cands"]}), -len(cl["cands"])))
        if not clusters:
            cands = []
        if not cands:
            if truncated:
                counts["skipped_budget"] += 1
                continue
            _write_fact(job, key, FactStatus.NOT_FOUND, schema.version)
            counts["not_found"] += 1
            continue
        summaries = [_summary(cl, n_agents, attr_def) for cl in clusters]
        top = summaries[0]
        if len(clusters) > 1:
            alts = [{"value_uz": s["value_uz"], "value": s["best"].value, "source_url": s["best"].source_url,
                     "quote": s["best"].quote, "agents": len(s["agents"]), "domains": sorted(s["domains"]),
                     "candidate_ids": [c.id for c in cl["cands"]]} for s, cl in zip(summaries, clusters)]
            _write_fact(job, key, FactStatus.CONFLICT, schema.version, top, clusters[0]["cands"], alts)
            counts["conflict"] += 1
            continue
        from django.conf import settings

        single_ok = settings.FACT_SINGLE_SOURCE_OK
        enough_sources = len(top["domains"]) >= (1 if single_ok else attr_def.get("min_sources", 1))
        enough_agents = single_ok or len(top["agents"]) >= 2 or not attr_def.get("critical") or n_agents == 1
        status = FactStatus.APPROVED if enough_sources and enough_agents else FactStatus.PENDING
        _write_fact(job, key, status, schema.version, top, clusters[0]["cands"])
        counts[status] += 1
    return dict(counts)
