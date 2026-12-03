"""Read/write helpers over the knowledge base. Used by the research pipeline, the DRF API and the bot."""
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import (
    ENTITY_MODELS,
    FIELD_KEYS,
    AttributeSchema,
    Country,
    Fact,
    FactStatus,
    Grant,
    University,
    ct_for,
)
from .schema_defaults import DEFAULTS


# --------------------------------------------------------------------------- schemas
@transaction.atomic
def load_default_schemas() -> list[tuple[str, int, list[str]]]:
    """Create v1 of each schema, or a new version when schema_defaults.py changed.

    Returns [(entity_type, new_version, changed_keys)] for schemas that changed (not first creation).
    """
    changed = []
    for entity_type, attrs in DEFAULTS.items():
        current = AttributeSchema.active(entity_type)
        if current is None:
            AttributeSchema.objects.create(entity_type=entity_type, version=1, attributes=attrs, note="defaults")
            continue
        candidate = AttributeSchema(entity_type=entity_type, version=current.version + 1, attributes=attrs)
        keys = candidate.changed_keys_since(current)
        if keys or len(attrs) != len(current.attributes):
            new = publish_schema_version(current, attrs, note="defaults updated")
            changed.append((entity_type, new.version, keys))
    return changed


def publish_schema_version(current: AttributeSchema, attrs: list[dict], note="") -> AttributeSchema:
    AttributeSchema.objects.filter(entity_type=current.entity_type).update(is_active=False)
    return AttributeSchema.objects.create(
        entity_type=current.entity_type, version=current.version + 1, attributes=attrs, note=note, is_active=True
    )


# --------------------------------------------------------------------------- reading facts
SHOWN_STATUSES = (FactStatus.APPROVED, FactStatus.PENDING)  # pending = evidence-checked, fewer independent domains


def facts_for(entity, include_inherited=True, statuses=SHOWN_STATUSES):
    """{attribute: Fact} for the entity; inherited parent facts fill keys the child lacks.

    Each returned fact keeps its own `.entity`, so callers can show "(Germaniya ma'lumoti)".
    """
    chain = [entity] + (entity.ancestors() if include_inherited else [])
    out = {}
    for node in chain:
        qs = Fact.objects.filter(content_type=ct_for(node), object_id=node.pk)
        if statuses:
            qs = qs.filter(status__in=statuses)
        for f in qs.select_related("content_type"):
            out.setdefault(f.attribute, f)
    return out


def coverage_counts(entity) -> dict:
    """Bootstrap progress for one entity: filled / not_found / conflict / pending / missing."""
    schema = AttributeSchema.active(entity.ENTITY_TYPE)
    keys = [a["key"] for a in schema.attributes] if schema else []
    rows = dict(
        Fact.objects.filter(content_type=ct_for(entity), object_id=entity.pk, attribute__in=keys).values_list("attribute", "status")
    )
    counts = {"filled": 0, "not_found": 0, "conflict": 0, "pending": 0, "stale": 0, "missing": 0, "total": len(keys)}
    for k in keys:
        st = rows.get(k)
        if st is None:
            counts["missing"] += 1
        elif st == FactStatus.APPROVED:
            counts["filled"] += 1
        else:
            counts[st] = counts.get(st, 0) + 1
    return counts


def get_entity(entity_type: str, pk: int):
    return ENTITY_MODELS[entity_type].objects.get(pk=pk)


# --------------------------------------------------------------------------- sync
def to_usd(amount, currency):
    rate = settings.FX_TO_USD.get((currency or "").upper())
    if amount is None or rate is None:
        return None
    try:
        return (Decimal(str(amount)) * Decimal(str(rate))).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError):
        return None


def _dec(x):
    try:
        return Decimal(str(x)) if x is not None else None
    except InvalidOperation:
        return None


def sync_entity_from_fact(fact: Fact):
    """Copy approved structured values into match columns (deterministic matching needs real columns)."""
    entity = fact.entity
    v = fact.value or {}
    # Match columns use evidence-checked values that are approved or merely short of independent domains (pending);
    # conflicts / stale / not_found clear them.
    approved = fact.status in (FactStatus.APPROVED, FactStatus.PENDING)
    if isinstance(entity, Country) and fact.attribute == "monthly_cost_total":
        entity.monthly_cost_usd = to_usd(v.get("number_max") or v.get("number_min"), v.get("currency")) if approved else None
        entity.save(update_fields=["monthly_cost_usd", "updated_at"])
    elif isinstance(entity, University) and fact.attribute in ("world_ranking", "fields_offered"):
        if fact.attribute == "world_ranking":
            n = v.get("number_min")
            entity.world_rank = int(n) if approved and n else None
            entity.ranking_name = (v.get("value_text") or "")[:64] if approved and n else ""
            entity.save(update_fields=["world_rank", "ranking_name", "updated_at"])
        else:
            items = [str(i).lower() for i in (v.get("items") or [])]
            entity.fields = [i for i in items if i in FIELD_KEYS] if approved else []
            entity.save(update_fields=["fields", "updated_at"])
    elif isinstance(entity, Grant):
        a, upd = fact.attribute, []
        items = [str(i).lower() for i in (v.get("items") or [])]
        if a == "eligible_levels":
            entity.levels = [i for i in items if i in {"bachelor", "master", "phd", "short"}] if approved else []
            upd = ["levels"]
        elif a == "eligible_fields":
            entity.fields_of_study = [i for i in items if i in FIELD_KEYS] if approved else []
            upd = ["fields_of_study"]
        elif a == "min_gpa":
            entity.min_gpa = _dec(v.get("number_min")) if approved else None
            upd = ["min_gpa"]
        elif a == "min_ielts":
            entity.min_ielts = _dec(v.get("number_min")) if approved else None
            upd = ["min_ielts"]
        elif a == "coverage":
            entity.coverage = (items[0] if items else "") if approved else ""
            upd = ["coverage"]
        elif a == "open_to_uzbek":
            entity.open_to_uzbek = v.get("boolean") if approved else None
            upd = ["open_to_uzbek"]
        elif a == "deadline" and approved and v.get("date"):
            import datetime as dt

            try:
                d = dt.date.fromisoformat(v["date"])
                entity.deadline_month, entity.deadline_day = d.month, d.day
                entity.next_deadline = d if d >= timezone.localdate() else entity.compute_next_deadline()
                upd = ["deadline_month", "deadline_day", "next_deadline"]
            except ValueError:
                pass
        if upd:
            entity.save(update_fields=upd + ["updated_at"])


def advance_grant_deadlines():
    """Roll recurring yearly deadlines forward once they pass."""
    today = timezone.localdate()
    n = 0
    for g in Grant.objects.filter(recurring=True, deadline_month__isnull=False).exclude(next_deadline__gte=today):
        g.next_deadline = g.compute_next_deadline(today)
        g.save(update_fields=["next_deadline"])
        n += 1
    return n


# --------------------------------------------------------------------------- comparison
def compare(entities, attribute_keys):
    """Rows for a side-by-side table: [{key, label, cells: [Fact|None per entity]}]."""
    if not entities:
        return []
    schema = AttributeSchema.active(entities[0].ENTITY_TYPE)
    labels = {a["key"]: a["label_uz"] for a in schema.attributes} if schema else {}
    per_entity = [facts_for(e) for e in entities]
    return [{"key": k, "label": labels.get(k, k), "cells": [fs.get(k) for fs in per_entity]} for k in attribute_keys]
