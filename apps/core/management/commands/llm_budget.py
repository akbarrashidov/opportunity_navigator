from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Count, Sum

from apps.core import llm
from apps.core.models import LLMSpend


class Command(BaseCommand):
    help = "Show LLM spend so far (by purpose), the cap, and the remaining OpenRouter balance."

    def handle(self, *args, **opts):
        for row in LLMSpend.objects.values("purpose").annotate(n=Count("id"), usd=Sum("cost_usd")).order_by("-usd"):
            self.stdout.write(f"{row['purpose']:<12} {row['n']:>5} calls  ${row['usd']:.4f}")
        self.stdout.write(f"total spent: ${llm.spent_usd():.4f} / cap ${settings.LLM_BUDGET_USD}")
        rem = llm.remaining_credit()
        self.stdout.write(f"OpenRouter remaining credit: {'unknown' if rem is None else f'${rem:.4f}'}")
