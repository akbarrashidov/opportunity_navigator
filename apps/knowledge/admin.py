"""Django admin = moderation panel: conflict queue, low-confidence/pending, stale facts, bootstrap progress."""
from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.contenttypes.admin import GenericTabularInline
from django.db.models import Q
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from apps.research.models import JobReason, JobStatus, ResearchJob

from . import services
from .models import (
    AttributeSchema,
    City,
    Company,
    ConflictFact,
    Country,
    Fact,
    FactEvidence,
    FactStatus,
    Grant,
    LowConfidenceFact,
    Program,
    SourceMap,
    StaleFact,
    University,
)


# --------------------------------------------------------------------------- facts
class FactForm(forms.ModelForm):
    choose_alternative = forms.TypedChoiceField(
        required=False, coerce=int, empty_value=None, label="Muqobil qiymatni tanlash (tasdiqlanadi)",
    )

    class Meta:
        model = Fact
        fields = ["value_uz", "value", "source_url", "quote", "status", "confidence", "moderation_note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        alts = (self.instance.alternatives or []) if self.instance.pk else []
        self.fields["choose_alternative"].choices = [("", "—")] + [
            (i, f"{a.get('value_uz', '')[:120]} ({a.get('agents')} agent, {len(a.get('domains', []))} domen)")
            for i, a in enumerate(alts)
        ]


def _apply(fact: Fact, status, note=""):
    fact.status = status
    if note:
        fact.moderation_note = note
    if status == FactStatus.APPROVED:
        fact.verified_at = fact.verified_at or timezone.now()
        fact.embedding = None
    fact.save()
    services.sync_entity_from_fact(fact)


@admin.action(description="✅ Tasdiqlash")
def approve(modeladmin, request, qs):
    for f in qs:
        _apply(f, FactStatus.APPROVED, f"tasdiqladi: {request.user}")
    messages.success(request, f"{qs.count()} ta fakt tasdiqlandi")


@admin.action(description="✖ Rad etish (topilmadi deb belgilash)")
def reject(modeladmin, request, qs):
    for f in qs:
        f.value, f.value_uz, f.source_url, f.quote, f.confidence = None, "", "", "", 0
        _apply(f, FactStatus.NOT_FOUND, f"rad etdi: {request.user}")


@admin.action(description="🔁 Agentlarni qayta ishga tushirish (shu atributlar uchun)")
def rerun(modeladmin, request, qs):
    from apps.research.tasks import enqueue_research

    groups = {}
    for f in qs:
        groups.setdefault((f.content_type.model, f.object_id), []).append(f.attribute)
    for (et, pk), attrs in groups.items():
        enqueue_research(et, pk, attrs, reason=JobReason.MANUAL)
    messages.info(request, f"{len(groups)} ta tadqiqot navbatga qo'yildi")


class FactEvidenceInline(admin.TabularInline):
    model = FactEvidence
    extra = 0
    readonly_fields = ["source_link", "domain", "quote", "language", "agent_run", "checked_at"]
    fields = readonly_fields
    can_delete = False

    @admin.display(description="Manba")
    def source_link(self, obj):
        return format_html('<a href="{}" target="_blank">{}</a>', obj.source_url, obj.source_url[:80])


@admin.register(Fact)
class FactAdmin(admin.ModelAdmin):
    form = FactForm
    list_display = ["entity_link", "attribute", "short_value", "status", "confidence", "evidence_count", "verified_at"]
    list_filter = ["status", "content_type", "attribute"]
    search_fields = ["value_uz", "quote", "attribute"]
    actions = [approve, reject, rerun]
    inlines = [FactEvidenceInline]
    readonly_fields = ["entity_link", "attribute", "language", "verified_at", "schema_version", "alternatives_table", "source_link"]
    fieldsets = [
        (None, {"fields": ["entity_link", "attribute", "status", "value_uz", "value", "confidence"]}),
        ("Manba", {"fields": ["source_link", "source_url", "quote", "language", "verified_at", "schema_version"]}),
        ("Moderatsiya", {"fields": ["alternatives_table", "choose_alternative", "moderation_note"]}),
    ]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("content_type").prefetch_related("evidence")

    @admin.display(description="Obyekt")
    def entity_link(self, obj):
        return f"{obj.content_type.model}: {obj.entity}"

    @admin.display(description="Qiymat")
    def short_value(self, obj):
        return (obj.value_uz or "—")[:100]

    @admin.display(description="Manbalar")
    def evidence_count(self, obj):
        return len(obj.evidence.all())

    @admin.display(description="Asosiy manba")
    def source_link(self, obj):
        return format_html('<a href="{}" target="_blank">{}</a>', obj.source_url, obj.source_url) if obj.source_url else "—"

    @admin.display(description="Agentlar topgan muqobillar")
    def alternatives_table(self, obj):
        if not obj.alternatives:
            return "—"
        rows = format_html_join(
            "", '<tr><td>{}</td><td>{}</td><td>{}</td><td><a href="{}" target="_blank">manba</a><br><i>{}</i></td></tr>',
            ((i, a.get("value_uz"), f"{a.get('agents')} agent / {', '.join(a.get('domains', []))}",
              a.get("source_url"), (a.get("quote") or "")[:300]) for i, a in enumerate(obj.alternatives)),
        )
        return format_html("<table><tr><th>#</th><th>Qiymat</th><th>Qo'llab-quvvatlash</th><th>Dalil</th></tr>{}</table>", rows)

    def save_model(self, request, obj, form, change):
        idx = form.cleaned_data.get("choose_alternative")
        if idx is not None and 0 <= idx < len(obj.alternatives or []):
            a = obj.alternatives[idx]
            obj.value, obj.value_uz, obj.source_url, obj.quote = a.get("value"), a.get("value_uz", ""), a.get("source_url", ""), a.get("quote", "")
            obj.status, obj.verified_at = FactStatus.APPROVED, timezone.now()
            obj.moderation_note = f"muqobil #{idx} tanlandi: {request.user}"
        if obj.status == FactStatus.APPROVED:
            obj.embedding = None
        super().save_model(request, obj, form, change)
        services.sync_entity_from_fact(obj)


@admin.register(ConflictFact)
class ConflictAdmin(FactAdmin):
    def get_queryset(self, request):
        return super().get_queryset(request).filter(status=FactStatus.CONFLICT)


@admin.register(LowConfidenceFact)
class LowConfidenceAdmin(FactAdmin):
    def get_queryset(self, request):
        return super().get_queryset(request).filter(
            Q(status=FactStatus.PENDING) | Q(status=FactStatus.APPROVED, confidence__lt=settings.LOW_CONFIDENCE_THRESHOLD)
        )


@admin.register(StaleFact)
class StaleAdmin(FactAdmin):
    def get_queryset(self, request):
        return super().get_queryset(request).filter(status=FactStatus.STALE)


# --------------------------------------------------------------------------- entities
class FactInline(GenericTabularInline):
    model = Fact
    extra = 0
    fields = ["attribute", "value_uz", "status", "confidence", "verified_at"]
    readonly_fields = fields
    can_delete = False
    show_change_link = True


class EntityAdmin(admin.ModelAdmin):
    inlines = [FactInline]
    search_fields = ["name", "name_uz"]
    actions = ["research_all"]

    @admin.action(description="🔁 To'liq qayta tadqiq qilish")
    def research_all(self, request, qs):
        from apps.research.tasks import enqueue_research

        for obj in qs:
            enqueue_research(obj.ENTITY_TYPE, obj.pk, reason=JobReason.MANUAL)
        messages.info(request, f"{qs.count()} ta obyekt navbatga qo'yildi")

    def _counts(self, obj):
        cache = getattr(self, "_cc", {})
        if obj.pk not in cache:
            cache[obj.pk] = services.coverage_counts(obj)
            self._cc = cache
        return cache[obj.pk]

    def changelist_view(self, request, extra_context=None):
        self._cc = {}
        return super().changelist_view(request, extra_context)

    @admin.display(description="To'ldirilgan")
    def filled(self, obj):
        c = self._counts(obj)
        return f"{c['filled']}/{c['total']}"

    @admin.display(description="Topilmadi")
    def not_found(self, obj):
        return self._counts(obj)["not_found"]

    @admin.display(description="Ziddiyat")
    def conflicts(self, obj):
        n = self._counts(obj)["conflict"]
        return format_html('<b style="color:#c00">{}</b>', n) if n else 0

    @admin.display(description="Kutilmoqda")
    def pending(self, obj):
        return self._counts(obj)["pending"]

    @admin.display(description="Tadqiqot")
    def research_state(self, obj):
        job = ResearchJob.objects.filter(content_type__model=obj.ENTITY_TYPE, object_id=obj.pk).order_by("-created_at").first()
        if not job:
            return "—"
        if job.status == JobStatus.RUNNING:
            done = job.runs.filter(status__in=[JobStatus.DONE, JobStatus.FAILED]).count()
            return f"ishlamoqda ({done}/{job.runs.count()} agent)"
        return job.get_status_display()


PROGRESS = ["filled", "not_found", "conflicts", "pending", "research_state"]


@admin.register(Country)
class CountryAdmin(EntityAdmin):
    list_display = ["__str__", "iso2"] + PROGRESS + ["universities_n", "grants_n", "discovery"]

    @admin.display(description="Univ.")
    def universities_n(self, obj):
        return obj.universities.count()

    @admin.display(description="Grantlar")
    def grants_n(self, obj):
        return obj.grants.count()

    @admin.display(description="Kashfiyot")
    def discovery(self, obj):
        return "✓" if obj.universities_discovered_at and obj.grants_discovered_at else "…"


@admin.register(City)
class CityAdmin(EntityAdmin):
    list_display = ["__str__", "country"] + PROGRESS
    list_filter = ["country"]


@admin.register(University)
class UniversityAdmin(EntityAdmin):
    list_display = ["__str__", "country", "city"] + PROGRESS
    list_filter = ["country"]


@admin.register(Program)
class ProgramAdmin(EntityAdmin):
    list_display = ["__str__", "university", "level"] + PROGRESS


@admin.register(Grant)
class GrantAdmin(EntityAdmin):
    list_display = ["__str__", "country", "coverage", "levels", "next_deadline", "open_to_uzbek"] + PROGRESS
    list_filter = ["country", "coverage", "open_to_uzbek"]


@admin.register(Company)
class CompanyAdmin(EntityAdmin):
    list_display = ["__str__", "country"] + PROGRESS


# --------------------------------------------------------------------------- schema / sources
class SchemaForm(forms.ModelForm):
    class Meta:
        model = AttributeSchema
        fields = ["entity_type", "attributes", "note"]


@admin.register(AttributeSchema)
class AttributeSchemaAdmin(admin.ModelAdmin):
    """Saving an edited schema publishes a NEW version; only new/changed keys get re-researched."""

    form = SchemaForm
    list_display = ["entity_type", "version", "is_active", "n_attributes", "note", "created_at"]
    list_filter = ["entity_type", "is_active"]

    @admin.display(description="Atributlar")
    def n_attributes(self, obj):
        return len(obj.attributes)

    def save_model(self, request, obj, form, change):
        if not change:
            current = AttributeSchema.active(obj.entity_type)
            if current:
                new = services.publish_schema_version(current, obj.attributes, obj.note)
                obj.pk = new.pk
                return
            obj.version = 1
            return super().save_model(request, obj, form, change)
        original = AttributeSchema.objects.get(pk=obj.pk)
        if original.attributes == obj.attributes:
            return super().save_model(request, obj, form, change)
        new = services.publish_schema_version(original, obj.attributes, obj.note or f"tahrir: {request.user}")
        messages.info(request, f"Yangi versiya v{new.version} yaratildi; o'zgargan atributlar qayta tadqiq qilinadi.")
        obj.pk = new.pk


@admin.register(SourceMap)
class SourceMapAdmin(admin.ModelAdmin):
    list_display = ["content_type", "object_id", "attribute", "url", "section", "last_checked_at", "last_changed_at", "failures"]
    list_filter = ["content_type", "attribute"]
    search_fields = ["url", "section"]
