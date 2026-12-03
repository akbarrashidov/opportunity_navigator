import logging

from celery import chord, shared_task
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.knowledge.models import ENTITY_MODELS, AttributeSchema, Country, Fact, FactStatus

from .models import AgentRun, JobReason, JobStatus, ResearchJob, ResearchSubscription

log = logging.getLogger(__name__)


def enqueue_research(entity_type: str, pk: int, attributes: list[str] | None = None, reason=JobReason.CREATED,
                     subscriber_chat_id: int | None = None, question: str = "") -> ResearchJob | None:
    """Create a job for (entity, attributes) and fan out N independent agents; consensus runs when all finish.

    Nothing is queued once the LLM budget is used up (llm.BudgetExceeded is raised to the caller).

    An identical job already queued/running is reused (idempotent bootstrap, repeated user questions).
    """
    from apps.core import llm

    llm.ensure_budget()
    schema = AttributeSchema.active(entity_type)
    if schema is None:
        log.warning("no active schema for %s", entity_type)
        return None
    keys = [a["key"] for a in schema.attributes]
    attributes = [k for k in (attributes or keys) if k in keys]
    if not attributes:
        return None
    ct = ContentType.objects.get(app_label="knowledge", model=entity_type)
    job = (ResearchJob.objects.filter(content_type=ct, object_id=pk, status__in=[JobStatus.QUEUED, JobStatus.RUNNING],
                                      attributes__contains=attributes).first())
    created = job is None
    if created:
        job = ResearchJob.objects.create(content_type=ct, object_id=pk, attributes=attributes,
                                         schema_version=schema.version, reason=reason)
    if subscriber_chat_id:
        ResearchSubscription.objects.get_or_create(job=job, chat_id=subscriber_chat_id, defaults={"question": question})
    if created:
        runs = [AgentRun.objects.create(job=job, agent_index=i, model=settings.RESEARCH_MODEL)
                for i in range(settings.AGENTS_PER_OBJECT)]
        sigs, job_id = [run_agent.s(r.pk) for r in runs], job.pk
        # Dispatch after commit so workers always see the job/run rows.
        transaction.on_commit(lambda: chord(sigs)(finalize_job.si(job_id)))
    return job


@shared_task(name="research.run_agent", acks_late=True)
def run_agent(run_id: int):
    from .agent import run_research_agent

    run = AgentRun.objects.select_related("job").get(pk=run_id)
    if run.status == JobStatus.DONE:
        return run_id  # redelivered after completion
    ResearchJob.objects.filter(pk=run.job_id, status=JobStatus.QUEUED).update(status=JobStatus.RUNNING)
    run_research_agent(run)
    return run_id


@shared_task(name="research.finalize_job")
def finalize_job(job_id: int):
    from apps.qa.tasks import embed_facts

    from .consensus import run_consensus

    job = ResearchJob.objects.get(pk=job_id)
    try:
        counts = run_consensus(job)
        budget_cut = job.runs.filter(stop_reason="budget").exists()
        job.status = JobStatus.PAUSED if budget_cut else JobStatus.DONE
    except Exception as e:
        log.exception("consensus failed for job %s", job_id)
        counts = {"error": str(e)[:500]}
        job.status = JobStatus.FAILED
    runs = list(job.runs.all())
    job.summary = {**counts, "agents_failed": sum(r.status == JobStatus.FAILED for r in runs),
                   "input_tokens": sum(r.input_tokens for r in runs), "output_tokens": sum(r.output_tokens for r in runs),
                   "cost_usd": round(sum(r.cost_usd for r in runs), 4)}
    job.finished_at = timezone.now()
    job.save()

    embed_facts.delay()
    notify_subscribers.delay(job.pk)
    if job.status == JobStatus.DONE and job.content_type.model == "country" and job.reason in (JobReason.CREATED, JobReason.BOOTSTRAP):
        country = Country.objects.get(pk=job.object_id)
        if country.universities_discovered_at is None:
            discover.delay(country.pk, "university")
        if country.grants_discovered_at is None:
            discover.delay(country.pk, "grant")
    return job.summary


@shared_task(name="research.discover", acks_late=True)
def discover(country_id: int, kind: str):
    from .discovery import discover as run_discovery

    from django.core.cache import cache

    lock = f"discover:{country_id}:{kind}"
    if not cache.add(lock, 1, timeout=8 * 3600):
        return "already running"
    try:
        country = Country.objects.get(pk=country_id)
        result = run_discovery(country, kind)
        if result["stop"] == "budget":
            return result  # not marked done: bootstrap will retry once there is budget again
        field = "universities_discovered_at" if kind == "university" else "grants_discovered_at"
        Country.objects.filter(pk=country_id).update(**{field: timezone.now()})
        return result
    finally:
        cache.delete(lock)


@shared_task(name="research.notify_subscribers")
def notify_subscribers(job_id: int):
    from apps.core.telegram import send_message
    from apps.knowledge.services import get_entity

    job = ResearchJob.objects.get(pk=job_id)
    subs = list(job.subscriptions.filter(notified_at__isnull=True))
    if not subs:
        return 0
    entity = get_entity(job.content_type.model, job.object_id)
    schema = AttributeSchema.objects.get(entity_type=job.content_type.model, version=job.schema_version)
    facts = Fact.objects.filter(content_type=job.content_type, object_id=job.object_id, attribute__in=job.attributes)
    lines = [f"✅ <b>{entity}</b> bo'yicha tekshiruv tugadi:"]
    for f in facts:
        label = (schema.attr(f.attribute) or {}).get("label_uz", f.attribute)
        if f.status == FactStatus.APPROVED:
            lines.append(f"• <b>{label}</b>: {f.value_uz}\n  <a href=\"{f.source_url}\">manba</a>")
        elif f.status == FactStatus.NOT_FOUND:
            lines.append(f"• <b>{label}</b>: ishonchli manbada topilmadi")
        else:
            lines.append(f"• <b>{label}</b>: moderator tekshiruvida")
    for s in subs:
        if send_message(s.chat_id, "\n".join(lines)):
            s.notified_at = timezone.now()
            s.save(update_fields=["notified_at"])
    return len(subs)


@shared_task(name="research.rerun_schema_changes")
def rerun_schema_changes(entity_type: str, version: int):
    new = AttributeSchema.objects.get(entity_type=entity_type, version=version)
    old = AttributeSchema.objects.filter(entity_type=entity_type, version__lt=version).order_by("-version").first()
    keys = new.changed_keys_since(old)
    if not keys:
        return 0
    model = ENTITY_MODELS[entity_type]
    n = 0
    for pk in model.objects.values_list("pk", flat=True):
        if enqueue_research(entity_type, pk, keys, reason=JobReason.SCHEMA):
            n += 1
    return n


@shared_task(name="research.refresh_stale_facts")
def refresh_stale_facts(limit: int = 500):
    from .refresh import expired_facts, refresh_fact

    stats, lost = {}, {}
    for fact in expired_facts()[:limit]:
        outcome = refresh_fact(fact)
        stats[outcome] = stats.get(outcome, 0) + 1
        if outcome in ("lost", "no_sources"):
            lost.setdefault((fact.content_type.model, fact.object_id), []).append(fact.attribute)
    for (et, pk), attrs in lost.items():
        enqueue_research(et, pk, attrs, reason=JobReason.REFRESH)
    return stats


@shared_task(name="research.mark_stale_facts")
def mark_stale_facts():
    from .refresh import mark_unverified_stale

    return mark_unverified_stale()


def entities_without_research(entity_type: str):
    """Entities that never got a job (e.g. created while the worker was down) — used by bootstrap."""
    model = ENTITY_MODELS[entity_type]
    ct = ContentType.objects.get(app_label="knowledge", model=entity_type)
    # Failed or budget-paused jobs don't count: those entities get researched again.
    researched = (ResearchJob.objects.filter(content_type=ct)
                  .exclude(status__in=[JobStatus.FAILED, JobStatus.PAUSED]).values("object_id"))
    return model.objects.exclude(pk__in=researched)
