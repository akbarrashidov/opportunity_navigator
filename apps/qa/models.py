from django.db import models
from pgvector.django import VectorField


class QACache(models.Model):
    """Semantic cache: a past answer is reused for a near-identical question while its facts are unchanged."""

    question = models.TextField()
    question_norm = models.CharField(max_length=500, db_index=True)
    embedding = VectorField(dimensions=1024, null=True)
    answer = models.TextField()
    fact_ids = models.JSONField(default=list)
    hits = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Savol-javob keshi"
        verbose_name_plural = "Savol-javob keshi"
