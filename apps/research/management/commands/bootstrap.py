"""Idempotent first-run setup; safe to run on every deploy.

1. Load/upgrade AttributeSchemas from schema_defaults.py (changed keys → targeted re-research).
2. Create the seed countries from settings.BOOTSTRAP_COUNTRIES (creation triggers research).
3. Re-enqueue any entity that never got a research job, and discovery for countries whose
   research finished but discovery never ran.
"""
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.knowledge.models import AttributeSchema, Country, EntityType, Fact
from apps.knowledge.services import load_default_schemas
from apps.research.models import JobReason, JobStatus, ResearchJob
from apps.research.tasks import discover, enqueue_research, entities_without_research


class Command(BaseCommand):
    help = "Seed schemas and countries, and start research for anything not yet researched."

    def add_arguments(self, parser):
        parser.add_argument("--no-research", action="store_true", help="Only seed data; do not enqueue agents.")
        parser.add_argument("--countries", default="", help="Comma-separated ISO2 codes to seed/research (default: all in settings).")

    def handle(self, *args, no_research=False, countries="", **opts):
        only = {c.strip().upper() for c in countries.split(",") if c.strip()}
        if no_research:
            settings.RESEARCH_AUTO_TRIGGER = False
        changed = load_default_schemas()
        for et, version, keys in changed:
            self.stdout.write(f"schema {et} → v{version}; re-research keys: {keys}")

        created = 0
        with transaction.atomic():
            for iso2, name, name_uz, langs in settings.BOOTSTRAP_COUNTRIES:
                if only and iso2 not in only:
                    continue
                _, was_created = Country.objects.get_or_create(
                    iso2=iso2, defaults={"name": name, "name_uz": name_uz, "languages": langs}
                )
                created += was_created
        self.stdout.write(f"countries: {created} created, {Country.objects.count()} total")
        if no_research:
            return

        from apps.core import llm

        try:
            llm.ensure_budget()
        except llm.BudgetExceeded as e:
            self.stdout.write(self.style.WARNING(f"research not started: {e}"))
            return
        requeued = 0
        for et in EntityType.values:
            for obj in entities_without_research(et):
                if ResearchJob.objects.filter(content_type__model=et, object_id=obj.pk,
                                              status__in=[JobStatus.QUEUED, JobStatus.RUNNING]).exists():
                    continue  # already queued (e.g. just created above by its on_commit hook)
                # Budget-paused before: research only attributes that still have no fact.
                done_keys = set(Fact.objects.filter(content_type__model=et, object_id=obj.pk).values_list("attribute", flat=True))
                schema = AttributeSchema.active(et)
                missing = [a["key"] for a in schema.attributes if a["key"] not in done_keys] if schema else None
                if missing == []:
                    continue
                try:
                    enqueue_research(et, obj.pk, missing, reason=JobReason.BOOTSTRAP)
                except llm.BudgetExceeded as e:
                    self.stdout.write(self.style.WARNING(f"stopped queueing: {e}"))
                    return
                requeued += 1
        for c in Country.objects.all():
            done = ResearchJob.objects.filter(content_type__model="country", object_id=c.pk, status=JobStatus.DONE).exists()
            if done and c.universities_discovered_at is None:
                discover.delay(c.pk, "university")
            if done and c.grants_discovered_at is None:
                discover.delay(c.pk, "grant")
        self.stdout.write(self.style.SUCCESS(f"bootstrap ok; re-enqueued {requeued} entities"))
