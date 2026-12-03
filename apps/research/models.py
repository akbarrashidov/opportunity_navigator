from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models


class JobReason(models.TextChoices):
    CREATED = "created", "Obyekt yaratildi"
    BOOTSTRAP = "bootstrap", "Bootstrap"
    SCHEMA = "schema", "Sxema o'zgardi"
    REFRESH = "refresh", "Yangilash (manba yo'qoldi)"
    ON_DEMAND = "on_demand", "Foydalanuvchi so'rovi"
    MANUAL = "manual", "Qo'lda"


class JobStatus(models.TextChoices):
    QUEUED = "queued", "Navbatda"
    RUNNING = "running", "Ishlamoqda"
    DONE = "done", "Tugadi"
    PAUSED = "paused", "Byudjet tugadi (to'xtatildi)"
    FAILED = "failed", "Xato"


class ResearchJob(models.Model):
    """One research pass over (entity, attributes) by N independent agents + consensus."""

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    entity = GenericForeignKey("content_type", "object_id")
    attributes = models.JSONField(default=list, help_text="Tadqiq qilinadigan atribut kalitlari")
    schema_version = models.PositiveIntegerField()
    reason = models.CharField(max_length=16, choices=JobReason.choices)
    status = models.CharField(max_length=16, choices=JobStatus.choices, default=JobStatus.QUEUED, db_index=True)
    summary = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Tadqiqot ishi"
        verbose_name_plural = "Tadqiqot ishlari"
        ordering = ["-created_at"]

    def __str__(self):
        return f"#{self.pk} {self.content_type.model}:{self.object_id} ({self.reason})"


class AgentRun(models.Model):
    job = models.ForeignKey(ResearchJob, on_delete=models.CASCADE, related_name="runs")
    agent_index = models.PositiveSmallIntegerField()
    model = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=JobStatus.choices, default=JobStatus.QUEUED)
    stop_reason = models.CharField(max_length=64, blank=True)
    turns = models.PositiveIntegerField(default=0)
    sources_submitted = models.PositiveIntegerField(default=0)
    consecutive_no_new = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveBigIntegerField(default=0)
    output_tokens = models.PositiveBigIntegerField(default=0)
    cost_usd = models.FloatField(default=0)
    error = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Agent ishi"
        verbose_name_plural = "Agent ishlari"
        constraints = [models.UniqueConstraint(fields=["job", "agent_index"], name="uniq_agent_per_job")]


class Candidate(models.Model):
    """A value one agent reported for one attribute from one source, plus our evidence-check verdict."""

    run = models.ForeignKey(AgentRun, on_delete=models.CASCADE, related_name="candidates")
    attribute = models.CharField(max_length=64)
    value = models.JSONField()
    value_uz = models.TextField()
    source_url = models.URLField(max_length=1000)
    domain = models.CharField(max_length=255)
    quote = models.TextField()
    language = models.CharField(max_length=8, blank=True)
    confidence = models.FloatField(default=0.5)
    verified = models.BooleanField(default=False)
    reject_reason = models.CharField(max_length=255, blank=True)
    section = models.CharField(max_length=500, blank=True)
    page_hash = models.CharField(max_length=64, blank=True)
    section_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Nomzod qiymat"
        verbose_name_plural = "Nomzod qiymatlar"
        indexes = [models.Index(fields=["run", "attribute"])]


class ResearchSubscription(models.Model):
    """A bot user waiting for an on-demand research result."""

    chat_id = models.BigIntegerField()
    job = models.ForeignKey(ResearchJob, on_delete=models.CASCADE, related_name="subscriptions")
    question = models.TextField(blank=True)
    notified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
