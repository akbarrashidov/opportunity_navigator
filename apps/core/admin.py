from django.conf import settings
from django.contrib import admin
from django.db.models import Sum

from .models import LLMSpend


@admin.register(LLMSpend)
class LLMSpendAdmin(admin.ModelAdmin):
    list_display = ["created_at", "purpose", "model", "prompt_tokens", "cached_tokens", "completion_tokens", "cost_usd"]
    list_filter = ["purpose", "model"]

    def changelist_view(self, request, extra_context=None):
        total = LLMSpend.objects.aggregate(s=Sum("cost_usd"))["s"] or 0
        extra_context = {**(extra_context or {}), "title": f"LLM xarajatlari — jami ${total:.4f} / limit ${settings.LLM_BUDGET_USD}"}
        return super().changelist_view(request, extra_context)
