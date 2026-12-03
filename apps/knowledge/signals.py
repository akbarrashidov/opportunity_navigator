"""Object created → (after commit) → research job on Celery."""
import logging

from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import ENTITY_MODELS

log = logging.getLogger(__name__)


def _on_created(sender, instance, created, raw=False, **kwargs):
    if not created or raw or not settings.RESEARCH_AUTO_TRIGGER:
        return
    from apps.core.llm import BudgetExceeded
    from apps.research.tasks import enqueue_research

    entity_type, pk = instance.ENTITY_TYPE, instance.pk

    def go():
        try:
            enqueue_research(entity_type, pk, reason="created")
        except BudgetExceeded as e:  # bootstrap re-queues it once the budget is raised
            log.warning("research for %s:%s not queued: %s", entity_type, pk, e)

    transaction.on_commit(go)


for _model in ENTITY_MODELS.values():
    post_save.connect(_on_created, sender=_model, dispatch_uid=f"research_on_create_{_model.__name__}")


@receiver(post_save, sender="knowledge.AttributeSchema", dispatch_uid="schema_version_rerun")
def _on_schema_version(sender, instance, created, raw=False, **kwargs):
    """A new active schema version → re-research only new/changed attributes, for every entity of that type."""
    if not created or raw or instance.version == 1 or not settings.RESEARCH_AUTO_TRIGGER:
        return
    from apps.research.tasks import rerun_schema_changes

    transaction.on_commit(lambda: rerun_schema_changes.delay(instance.entity_type, instance.version))
