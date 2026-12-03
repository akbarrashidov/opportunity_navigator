from django.db import models


class LLMSpend(models.Model):
    """One OpenRouter request and what it cost (usage.cost, includes web-search tool cost)."""

    purpose = models.CharField(max_length=32, db_index=True)
    model = models.CharField(max_length=100)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    cached_tokens = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "LLM xarajati"
        verbose_name_plural = "LLM xarajatlari"
