"""Knowledge base: entity hierarchy, attribute schemas, facts and their sources.

Hierarchy: Country → City → University → Program; Grant and Company hang off a country
(and optionally a university). A child never re-researches its parent's attributes: country
facts are read through `entity.ancestors()` (see services.facts_for).
"""
import hashlib
import json

from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.utils import timezone
from pgvector.django import VectorField


class EntityType(models.TextChoices):
    COUNTRY = "country", "Davlat"
    CITY = "city", "Shahar"
    UNIVERSITY = "university", "Universitet"
    PROGRAM = "program", "Dastur"
    GRANT = "grant", "Grant"
    COMPANY = "company", "Kompaniya"


class Entity(models.Model):
    ENTITY_TYPE: str = ""

    name = models.CharField(max_length=255)
    name_uz = models.CharField(max_length=255, blank=True)
    website = models.URLField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    facts = GenericRelation("knowledge.Fact")

    class Meta:
        abstract = True
        ordering = ["name"]

    def __str__(self):
        return self.name_uz or self.name

    def parent(self):
        return None

    def ancestors(self):
        node, out = self.parent(), []
        while node is not None:
            out.append(node)
            node = node.parent()
        return out

    def country_obj(self):
        if self.ENTITY_TYPE == EntityType.COUNTRY:
            return self
        for a in self.ancestors():
            if a.ENTITY_TYPE == EntityType.COUNTRY:
                return a
        return None

    def local_languages(self):
        c = self.country_obj()
        return list(c.languages) if c else []

    def context_line(self):
        """Human-readable location of the entity in the hierarchy, for agent prompts."""
        chain = [self] + self.ancestors()
        return " / ".join(f"{e.ENTITY_TYPE}: {e.name}" for e in reversed(chain))


class Country(Entity):
    ENTITY_TYPE = EntityType.COUNTRY
    iso2 = models.CharField(max_length=2, unique=True)
    languages = ArrayField(models.CharField(max_length=8), default=list, help_text="Mahalliy tillar (ISO 639-1)")
    # Denormalised from approved facts, used only for deterministic matching / sorting.
    monthly_cost_usd = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    universities_discovered_at = models.DateTimeField(null=True, blank=True)
    grants_discovered_at = models.DateTimeField(null=True, blank=True)

    class Meta(Entity.Meta):
        verbose_name = "Davlat"
        verbose_name_plural = "Davlatlar"


class City(Entity):
    ENTITY_TYPE = EntityType.CITY
    country = models.ForeignKey(Country, on_delete=models.CASCADE, related_name="cities")

    class Meta(Entity.Meta):
        verbose_name = "Shahar"
        verbose_name_plural = "Shaharlar"
        constraints = [models.UniqueConstraint(fields=["country", "name"], name="uniq_city")]

    def parent(self):
        return self.country


class University(Entity):
    ENTITY_TYPE = EntityType.UNIVERSITY
    country = models.ForeignKey(Country, on_delete=models.CASCADE, related_name="universities")
    city = models.ForeignKey(City, on_delete=models.SET_NULL, null=True, blank=True, related_name="universities")
    ror_id = models.CharField(max_length=64, blank=True)
    openalex_id = models.CharField(max_length=64, blank=True)
    wikidata_id = models.CharField(max_length=32, blank=True)
    discovered_for_fields = ArrayField(models.CharField(max_length=64), default=list, blank=True)
    # Denormalised from facts (knowledge.sync) for sorting / filtering.
    world_rank = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    ranking_name = models.CharField(max_length=64, blank=True, help_text="e.g. QS 2026")
    fields = ArrayField(models.CharField(max_length=32), default=list, blank=True)

    class Meta(Entity.Meta):
        verbose_name = "Universitet"
        verbose_name_plural = "Universitetlar"
        constraints = [models.UniqueConstraint(fields=["country", "name"], name="uniq_university")]

    def parent(self):
        return self.city or self.country


class Program(Entity):
    ENTITY_TYPE = EntityType.PROGRAM
    university = models.ForeignKey(University, on_delete=models.CASCADE, related_name="programs")
    level = models.CharField(max_length=16, blank=True)
    field = models.CharField(max_length=64, blank=True)

    class Meta(Entity.Meta):
        verbose_name = "Dastur"
        verbose_name_plural = "Dasturlar"
        constraints = [models.UniqueConstraint(fields=["university", "name", "level"], name="uniq_program")]

    def parent(self):
        return self.university


class Level(models.TextChoices):
    BACHELOR = "bachelor", "Bakalavr"
    MASTER = "master", "Magistratura"
    PHD = "phd", "PhD"
    SHORT = "short", "Qisqa muddatli / almashinuv"


FIELDS = [
    ("engineering", "Muhandislik"),
    ("it", "IT / Kompyuter fanlari"),
    ("natural_sciences", "Tabiiy fanlar"),
    ("medicine", "Tibbiyot"),
    ("business", "Biznes / Iqtisodiyot"),
    ("social_sciences", "Ijtimoiy fanlar"),
    ("humanities", "Gumanitar fanlar"),
    ("law", "Huquq"),
    ("education", "Pedagogika"),
    ("arts", "San'at / Dizayn"),
    ("agriculture", "Qishloq xo'jaligi"),
]
FIELD_KEYS = [k for k, _ in FIELDS]


class Grant(Entity):
    ENTITY_TYPE = EntityType.GRANT
    country = models.ForeignKey(Country, on_delete=models.CASCADE, null=True, blank=True, related_name="grants")
    university = models.ForeignKey(University, on_delete=models.CASCADE, null=True, blank=True, related_name="grants")
    provider = models.CharField(max_length=255, blank=True)
    recurring = models.BooleanField(default=True)

    # --- Match fields: synced from approved facts (knowledge.sync), queried with plain SQL rules.
    levels = ArrayField(models.CharField(max_length=16), default=list, blank=True)
    fields_of_study = ArrayField(models.CharField(max_length=32), default=list, blank=True, help_text="Bo'sh = barcha yo'nalishlar")
    min_gpa = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True, help_text="5 ballik shkala")
    min_ielts = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    coverage = models.CharField(max_length=16, blank=True, help_text="full / partial / tuition")
    open_to_uzbek = models.BooleanField(null=True, blank=True)
    deadline_month = models.PositiveSmallIntegerField(null=True, blank=True)
    deadline_day = models.PositiveSmallIntegerField(null=True, blank=True)
    next_deadline = models.DateField(null=True, blank=True, db_index=True)

    class Meta(Entity.Meta):
        verbose_name = "Grant"
        verbose_name_plural = "Grantlar"
        constraints = [models.UniqueConstraint(fields=["country", "name"], name="uniq_grant")]

    def parent(self):
        return self.university or self.country

    def compute_next_deadline(self, today=None):
        import calendar
        import datetime as dt

        if not self.deadline_month:
            return self.next_deadline
        today = today or timezone.localdate()
        for year in (today.year, today.year + 1):
            day = min(self.deadline_day or 1, calendar.monthrange(year, self.deadline_month)[1])
            d = dt.date(year, self.deadline_month, day)
            if d >= today:
                return d
        return None


class Company(Entity):
    ENTITY_TYPE = EntityType.COMPANY
    country = models.ForeignKey(Country, on_delete=models.CASCADE, null=True, blank=True, related_name="companies")

    class Meta(Entity.Meta):
        verbose_name = "Kompaniya"
        verbose_name_plural = "Kompaniyalar"

    def parent(self):
        return self.country


ENTITY_MODELS = {m.ENTITY_TYPE: m for m in (Country, City, University, Program, Grant, Company)}


# --------------------------------------------------------------------------- schema
class AttributeSchema(models.Model):
    """Versioned list of attributes to research for one entity type.

    `attributes` is a list of dicts:
      key, label_uz, description, value_type (text|money|number|date|list|enum|bool),
      options (for enum/list), ttl_days, critical, min_sources
    Editing in admin creates a new version; only new/changed keys are re-researched.
    """

    entity_type = models.CharField(max_length=16, choices=EntityType.choices)
    version = models.PositiveIntegerField()
    attributes = models.JSONField()
    is_active = models.BooleanField(default=True)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Atribut sxemasi"
        verbose_name_plural = "Atribut sxemalari"
        ordering = ["entity_type", "-version"]
        constraints = [models.UniqueConstraint(fields=["entity_type", "version"], name="uniq_schema_version")]

    def __str__(self):
        return f"{self.entity_type} v{self.version}"

    @classmethod
    def active(cls, entity_type):
        return cls.objects.filter(entity_type=entity_type, is_active=True).order_by("-version").first()

    def by_key(self):
        return {a["key"]: a for a in self.attributes}

    def attr(self, key):
        return self.by_key().get(key)

    @staticmethod
    def definition_hash(attr: dict) -> str:
        return hashlib.sha256(json.dumps(attr, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]

    def changed_keys_since(self, older: "AttributeSchema | None") -> list[str]:
        if older is None:
            return [a["key"] for a in self.attributes]
        old = {a["key"]: self.definition_hash(a) for a in older.attributes}
        return [a["key"] for a in self.attributes if old.get(a["key"]) != self.definition_hash(a)]


# --------------------------------------------------------------------------- facts
class FactStatus(models.TextChoices):
    PENDING = "pending", "Kutilmoqda"
    APPROVED = "approved", "Tasdiqlangan"
    CONFLICT = "conflict", "Ziddiyat"
    STALE = "stale", "Eskirgan"
    NOT_FOUND = "not_found", "Topilmadi"


class Fact(models.Model):
    """Current consolidated value of one attribute of one entity (one row per entity+attribute).

    Previous values are kept in FactRevision; every supporting source is a FactEvidence row.
    """

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    entity = GenericForeignKey("content_type", "object_id")
    attribute = models.CharField(max_length=64)

    value = models.JSONField(null=True, blank=True, help_text="Strukturali qiymat (raqamlar, birlik, valyuta, ro'yxat)")
    value_uz = models.TextField(blank=True, help_text="O'zbek tilidagi qiymat")
    source_url = models.URLField(max_length=1000, blank=True)
    quote = models.TextField(blank=True, help_text="Manbadan so'zma-so'z iqtibos")
    language = models.CharField(max_length=8, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    confidence = models.FloatField(default=0)
    status = models.CharField(max_length=16, choices=FactStatus.choices, default=FactStatus.PENDING, db_index=True)
    schema_version = models.PositiveIntegerField(default=1)
    alternatives = models.JSONField(default=list, blank=True, help_text="Ziddiyatda: agentlar topgan muqobil qiymatlar")
    moderation_note = models.TextField(blank=True)
    embedding = VectorField(dimensions=1024, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Fakt"
        verbose_name_plural = "Faktlar"
        constraints = [models.UniqueConstraint(fields=["content_type", "object_id", "attribute"], name="uniq_fact")]
        indexes = [models.Index(fields=["content_type", "object_id"]), models.Index(fields=["status", "verified_at"])]

    def __str__(self):
        return f"{self.entity} · {self.attribute}"

    @property
    def entity_type(self):
        return self.content_type.model

    def schema_attr(self):
        schema = AttributeSchema.active(self.content_type.model)
        return schema.attr(self.attribute) if schema else None

    def ttl_days(self):
        a = self.schema_attr()
        return (a or {}).get("ttl_days", 180)

    def is_expired(self, now=None):
        if not self.verified_at:
            return True
        now = now or timezone.now()
        return (now - self.verified_at).days >= self.ttl_days()


class FactEvidence(models.Model):
    fact = models.ForeignKey(Fact, on_delete=models.CASCADE, related_name="evidence")
    source_url = models.URLField(max_length=1000)
    domain = models.CharField(max_length=255)
    quote = models.TextField()
    language = models.CharField(max_length=8, blank=True)
    agent_run = models.ForeignKey("research.AgentRun", on_delete=models.SET_NULL, null=True, blank=True)
    checked_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Dalil"
        verbose_name_plural = "Dalillar"


class FactRevision(models.Model):
    fact = models.ForeignKey(Fact, on_delete=models.CASCADE, related_name="revisions")
    value = models.JSONField(null=True)
    value_uz = models.TextField(blank=True)
    source_url = models.URLField(max_length=1000, blank=True)
    quote = models.TextField(blank=True)
    status = models.CharField(max_length=16)
    reason = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class SourceMap(models.Model):
    """Where a fact was found: URL + section, with hashes so refresh can skip unchanged pages."""

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    entity = GenericForeignKey("content_type", "object_id")
    attribute = models.CharField(max_length=64)
    url = models.URLField(max_length=1000)
    section = models.CharField(max_length=500, blank=True, help_text="Iqtibos joylashgan bo'lim sarlavhasi")
    quote = models.TextField(blank=True)
    page_hash = models.CharField(max_length=64)
    section_hash = models.CharField(max_length=64, blank=True)
    last_checked_at = models.DateTimeField(default=timezone.now)
    last_changed_at = models.DateTimeField(default=timezone.now)
    last_http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    failures = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "Manba xaritasi"
        verbose_name_plural = "Manba xaritasi"
        constraints = [models.UniqueConstraint(fields=["content_type", "object_id", "attribute", "url"], name="uniq_sourcemap")]


class FetchedPage(models.Model):
    """Our own copy of a page's text (evidence check + refresh). Short-lived cache keyed by URL."""

    url = models.URLField(max_length=1000, unique=True)
    status_code = models.PositiveSmallIntegerField(null=True)
    text = models.TextField(blank=True)
    sections = models.JSONField(default=list, help_text="[[heading, text], ...]")
    page_hash = models.CharField(max_length=64, blank=True)
    fetched_at = models.DateTimeField(default=timezone.now)
    error = models.CharField(max_length=255, blank=True)


def ct_for(model_or_obj):
    return ContentType.objects.get_for_model(model_or_obj)


# --------------------------------------------------------------------------- moderation queues (admin proxies)
class ConflictFact(Fact):
    class Meta:
        proxy = True
        verbose_name = "Ziddiyat"
        verbose_name_plural = "1. Ziddiyatlar navbati"


class LowConfidenceFact(Fact):
    class Meta:
        proxy = True
        verbose_name = "Past ishonchli fakt"
        verbose_name_plural = "2. Past ishonchli / kutilayotgan faktlar"


class StaleFact(Fact):
    class Meta:
        proxy = True
        verbose_name = "Eskirgan fakt"
        verbose_name_plural = "3. Eskirgan faktlar"
