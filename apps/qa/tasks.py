from celery import shared_task

from apps.knowledge.models import AttributeSchema, Fact, FactStatus

from . import embeddings


def fact_text(f: Fact) -> str:
    schema = AttributeSchema.active(f.content_type.model)
    label = ((schema.attr(f.attribute) if schema else None) or {}).get("label_uz", f.attribute)
    e = f.entity
    where = e.context_line() if e else ""
    return f"{where} — {label}: {f.value_uz}"


@shared_task(name="qa.embed_facts")
def embed_facts(batch: int = 64):
    if not embeddings.enabled():
        return 0
    n = 0
    while True:
        facts = list(Fact.objects.filter(status=FactStatus.APPROVED, embedding__isnull=True).select_related("content_type")[:batch])
        if not facts:
            return n
        for f, vec in zip(facts, embeddings.embed([fact_text(f) for f in facts], "document")):
            Fact.objects.filter(pk=f.pk).update(embedding=vec)
        n += len(facts)
