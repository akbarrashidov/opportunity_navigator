"""DRF API for the web platform (React, /app/). The bot uses the same services directly."""
import uuid
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.cache import cache
from django.db.models import Case, Count, F, IntegerField, Q, Value, When
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.response import Response

from apps.students.models import StudentProfile
from apps.students.services import matched_grants

from . import services
from .models import FIELDS, AttributeSchema, Country, Fact, FactStatus, Grant, Level, University, ct_for

COMPARE_GROUPS = [
    {"key": "cost", "label": "Xarajatlar", "attrs": ["rent_monthly", "food_monthly", "transport_monthly", "monthly_cost_total",
                                                    "tuition_range", "hidden_costs"]},
    {"key": "work", "label": "Ish va viza", "attrs": ["student_work_hours", "part_time_wage", "post_study_work_visa",
                                                     "residence_path", "visa_requirements_uz", "visa_refusal_reasons"]},
    {"key": "life", "label": "Hayot", "attrs": ["safety", "healthcare_students", "language_requirements", "uzbek_community",
                                               "graduate_job_market"]},
    {"key": "study", "label": "Ta'lim va grantlar", "attrs": ["top_universities_by_field", "country_scholarships"]},
]


class FactSerializer(serializers.ModelSerializer):
    label = serializers.SerializerMethodField()
    inherited_from = serializers.SerializerMethodField()

    class Meta:
        model = Fact
        fields = ["id", "attribute", "label", "value_uz", "value", "source_url", "quote", "language", "verified_at",
                  "confidence", "status", "inherited_from", "sources"]

    sources = serializers.SerializerMethodField()

    def get_label(self, f):
        a = f.schema_attr()
        return a["label_uz"] if a else f.attribute

    def get_inherited_from(self, f):
        owner = self.context.get("owner")
        if owner is None or (f.content_type.model == owner.ENTITY_TYPE and f.object_id == owner.pk):
            return None
        return str(f.entity)

    def get_sources(self, f):
        if not self.context.get("with_sources"):
            return None
        return [{"url": e.source_url, "domain": e.domain, "quote": e.quote} for e in f.evidence.all()]


def _facts(entity, include_inherited=False):
    schema = AttributeSchema.active(entity.ENTITY_TYPE)
    order = {a["key"]: i for i, a in enumerate(schema.attributes)} if schema else {}
    facts = sorted(services.facts_for(entity, include_inherited=include_inherited).values(),
                   key=lambda f: order.get(f.attribute, 999))
    missing = [a["label_uz"] for a in (schema.attributes if schema else [])
               if a["key"] not in {f.attribute for f in facts}]
    data = FactSerializer(facts, many=True, context={"owner": entity, "with_sources": True}).data
    return {"facts": data, "missing": missing}


def _fact_values(model, ids, keys):
    """{object_id: {attribute: value_uz}} (shown statuses), for list views."""
    out = {}
    for oid, attr, val, st in Fact.objects.filter(content_type=ct_for(model), object_id__in=ids, attribute__in=keys,
                                                   status__in=services.SHOWN_STATUSES).values_list(
            "object_id", "attribute", "value_uz", "status"):
        out.setdefault(oid, {})[attr] = {"text": val, "pending": st == FactStatus.PENDING}
    return out


# --------------------------------------------------------------------------- serializers
class CountrySerializer(serializers.ModelSerializer):
    universities_count = serializers.IntegerField(read_only=True, default=None)
    grants_count = serializers.IntegerField(read_only=True, default=None)

    class Meta:
        model = Country
        fields = ["id", "name", "name_uz", "iso2", "monthly_cost_usd", "universities_count", "grants_count"]


class UniversitySerializer(serializers.ModelSerializer):
    country_iso2 = serializers.CharField(source="country.iso2", read_only=True)
    country_name = serializers.SerializerMethodField()
    city_name = serializers.CharField(source="city.name", read_only=True, default=None)
    title = serializers.SerializerMethodField()

    class Meta:
        model = University
        fields = ["id", "title", "name", "name_uz", "country", "country_iso2", "country_name", "city", "city_name", "website",
                  "world_rank", "ranking_name", "fields"]

    def get_country_name(self, u):
        return str(u.country)

    def get_title(self, u):
        return str(u)


class GrantSerializer(serializers.ModelSerializer):
    country_iso2 = serializers.CharField(source="country.iso2", read_only=True, default=None)
    country_name = serializers.SerializerMethodField()
    university_name = serializers.SerializerMethodField()
    title = serializers.SerializerMethodField()

    class Meta:
        model = Grant
        fields = ["id", "title", "name", "name_uz", "provider", "country", "country_iso2", "country_name", "university",
                  "university_name", "website", "coverage", "levels", "fields_of_study", "min_gpa", "min_ielts",
                  "open_to_uzbek", "next_deadline", "recurring"]

    def get_country_name(self, g):
        return str(g.country) if g.country else None

    def get_university_name(self, g):
        return str(g.university) if g.university else None

    def get_title(self, g):
        return str(g)


def _with_extras(objs, model, keys, data):
    vals = _fact_values(model, [o.pk for o in objs], keys)
    for d in data:
        d["highlights"] = vals.get(d["id"], {})
    return data


# --------------------------------------------------------------------------- viewsets
class _EntityViewSet(viewsets.ReadOnlyModelViewSet):
    list_keys: list[str] = []

    @action(detail=True)
    def facts(self, request, pk=None):
        return Response(_facts(self.get_object()))

    def list(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(qs)
        objs = page if page is not None else list(qs)
        data = self.get_serializer(objs, many=True).data
        if self.list_keys:
            data = _with_extras(objs, self.queryset.model, self.list_keys, data)
        return self.get_paginated_response(data) if page is not None else Response(data)


class CountryViewSet(_EntityViewSet):
    queryset = Country.objects.all()
    serializer_class = CountrySerializer
    pagination_class = None

    def get_queryset(self):
        return Country.objects.annotate(
            universities_count=Count("universities", distinct=True),
            grants_count=Count("grants", filter=~Q(grants__open_to_uzbek=False), distinct=True),
        ).order_by("name_uz")


class UniversityViewSet(_EntityViewSet):
    queryset = University.objects.select_related("country", "city")
    serializer_class = UniversitySerializer
    list_keys = ["tuition", "application_deadlines"]

    def get_queryset(self):
        p = self.request.query_params
        qs = super().get_queryset()
        if p.get("ordering") == "name":
            qs = qs.order_by("name")
        else:  # world ranking first (unranked last), then name
            qs = qs.order_by(F("world_rank").asc(nulls_last=True), "name")
        if p.get("field"):
            qs = qs.filter(fields__contains=[p["field"]])
        if p.get("ranked") == "1":
            qs = qs.filter(world_rank__isnull=False)
        if p.get("country"):
            qs = qs.filter(country_id=p["country"]) if p["country"].isdigit() else qs.filter(country__iso2__iexact=p["country"])
        for w in (p.get("q") or "").split():
            qs = qs.filter(Q(name__icontains=w) | Q(name_uz__icontains=w) | Q(city__name__icontains=w))
        return qs

    @action(detail=True)
    def grants(self, request, pk=None):
        gs = Grant.objects.filter(university_id=pk).select_related("country", "university")
        return Response(GrantSerializer(gs, many=True).data)


def _dec(v):
    try:
        return Decimal(str(v)) if v not in (None, "") else None
    except InvalidOperation:
        return None


class GrantViewSet(_EntityViewSet):
    queryset = Grant.objects.select_related("country", "university")
    serializer_class = GrantSerializer
    list_keys = ["amount", "deadline"]

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("include_closed") != "1":
            qs = qs.exclude(open_to_uzbek=False)
        if p.get("country"):
            qs = qs.filter(country_id=p["country"]) if p["country"].isdigit() else qs.filter(country__iso2__iexact=p["country"])
        if p.get("level"):
            qs = qs.filter(Q(levels=[]) | Q(levels__contains=[p["level"]]))
        if p.get("field"):
            qs = qs.filter(Q(fields_of_study=[]) | Q(fields_of_study__contains=[p["field"]]))
        if p.get("coverage"):
            qs = qs.filter(coverage=p["coverage"])
        if (ielts := _dec(p.get("ielts"))) is not None:
            qs = qs.filter(Q(min_ielts__isnull=True) | Q(min_ielts__lte=ielts))
        if p.get("university"):
            qs = qs.filter(university_id=p["university"])
        for w in (p.get("q") or "").split():
            qs = qs.filter(Q(name__icontains=w) | Q(name_uz__icontains=w) | Q(provider__icontains=w))
        if p.get("ordering") == "name":
            return qs.order_by("name")
        today = timezone.localdate()
        # upcoming deadlines first (nearest first), then unknown, then already passed
        rank = Case(When(next_deadline__gte=today, then=Value(0)), When(next_deadline__isnull=True, then=Value(1)),
                    default=Value(2), output_field=IntegerField())
        return qs.order_by(rank, "next_deadline", "name")


# --------------------------------------------------------------------------- misc endpoints
@api_view(["GET"])
def meta(request):
    """Static choices + headline numbers for the web app."""
    return Response({
        "levels": [{"key": k, "label": v} for k, v in Level.choices],
        "fields": [{"key": k, "label": v} for k, v in FIELDS],
        "coverage": [{"key": "full", "label": "To'liq (o'qish + yashash)"}, {"key": "partial", "label": "Qisman"},
                     {"key": "tuition", "label": "Faqat o'qish puli"}],
        "compare_groups": COMPARE_GROUPS,
        "stats": {
            "countries": Country.objects.count(),
            "universities": University.objects.count(),
            "grants": Grant.objects.exclude(open_to_uzbek=False).count(),
            "facts": Fact.objects.filter(status__in=services.SHOWN_STATUSES).count(),
            "approved": Fact.objects.filter(status=FactStatus.APPROVED).count(),
        },
    })


@api_view(["GET"])
def compare_countries(request):
    """/api/compare/?ids=1,2,3&attrs=rent_monthly,student_work_hours  (ids may also be ISO2 codes)"""
    raw = [i for i in request.query_params.get("ids", "").split(",") if i]
    countries = list(Country.objects.filter(Q(pk__in=[int(i) for i in raw if i.isdigit()]) |
                                            Q(iso2__in=[i.upper() for i in raw if not i.isdigit()])))
    attrs = [a for a in request.query_params.get("attrs", "").split(",") if a] or \
        [a["key"] for a in AttributeSchema.active("country").attributes]
    rows = services.compare(countries, attrs)
    return Response({
        "countries": CountrySerializer(countries, many=True).data,
        "rows": [{"key": r["key"], "label": r["label"],
                  "cells": [FactSerializer(c).data if c else None for c in r["cells"]]} for r in rows],
    })


def _profile_from(d) -> StudentProfile:
    return StudentProfile(level=d.get("level") or "", field=d.get("field") or "", gpa=_dec(d.get("gpa")),
                          ielts=_dec(d.get("ielts")), budget_usd_month=int(d["budget_usd_month"]) if str(
                              d.get("budget_usd_month") or "").isdigit() else None)


@api_view(["POST"])
def match(request):
    """Body: {level, field, gpa, ielts, budget_usd_month, countries: [iso2]} → grants ranked by fit score (no LLM)."""
    from apps.students.services import ranked_grants

    d = request.data
    cs = [str(c).upper() for c in (d.get("countries") or []) if not str(c).isdigit()]
    ranked = ranked_grants(_profile_from(d), cs)
    top = ranked[:100]
    grants = [g for g, _ in top]
    data = _with_extras(grants, Grant, ["amount", "deadline"], GrantSerializer(grants, many=True).data)
    for row, (_, m) in zip(data, top):
        row["match"] = m
    return Response({"count": len(ranked), "results": data})


@api_view(["POST"])
def chat(request):
    """Body: {message, session?, profile?} → {answer, facts, session}. Uses the same tool agent as the bot."""
    from apps.core.llm import LLMError
    from apps.qa import agent

    from apps.students.api import profile_json
    from apps.students.auth import profile_for

    student = profile_for(request)
    if not student:
        return Response({"error": "Avval Telegram orqali kiring."}, status=401)
    msg = (request.data.get("message") or "").strip()
    if not msg:
        return Response({"error": "message required"}, status=400)
    session = str(request.data.get("session") or "")[:64] or uuid.uuid4().hex
    from apps.qa.limits import check, record_tokens

    verdict = check(student.pk)
    if not verdict.ok:
        return Response({"error": verdict.message, "limit": True, "coins": student.coins,
                         "price": settings.COIN_PRICE_EXTRA_LIMIT}, status=429)
    if request.data.get("reset"):
        agent.reset(f"web:{session}")
    try:
        text, facts, tokens = agent.run(msg, f"web:{session}", profile=profile_json(student))
        verdict = record_tokens(student.pk, tokens)
    except LLMError:
        return Response({"error": "Hozir javob bera olmadim. Birozdan so'ng qayta urinib ko'ring."}, status=503)
    return Response({"answer": text, "session": session, "limit_left": round(verdict.left_ratio, 3),
                     "facts": [{"id": f.pk, "label": (f.schema_attr() or {}).get("label_uz", f.attribute),
                                "entity": str(f.entity), "source_url": f.source_url,
                                "verified_at": f.verified_at, "status": f.status} for f in facts]})
