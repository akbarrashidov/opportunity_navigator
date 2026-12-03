from django.contrib import admin
from django.utils.html import format_html

from .models import AgentRun, Candidate, ResearchJob, ResearchSubscription


class AgentRunInline(admin.TabularInline):
    model = AgentRun
    extra = 0
    can_delete = False
    fields = ["agent_index", "model", "status", "stop_reason", "turns", "sources_submitted", "consecutive_no_new",
              "input_tokens", "output_tokens", "error", "started_at", "finished_at"]
    readonly_fields = fields


@admin.register(ResearchJob)
class ResearchJobAdmin(admin.ModelAdmin):
    list_display = ["id", "content_type", "object_id", "entity", "reason", "status", "n_attributes", "summary", "created_at", "finished_at"]
    list_filter = ["status", "reason", "content_type"]
    inlines = [AgentRunInline]
    readonly_fields = ["content_type", "object_id", "attributes", "schema_version", "reason", "status", "summary", "finished_at"]

    @admin.display(description="Atr.")
    def n_attributes(self, obj):
        return len(obj.attributes)


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ["id", "run", "attribute", "short_value", "domain", "verified", "reject_reason", "confidence"]
    list_filter = ["verified", "attribute"]
    search_fields = ["value_uz", "quote", "source_url"]

    @admin.display(description="Qiymat")
    def short_value(self, obj):
        return format_html('<span title="{}">{}</span>', obj.quote, obj.value_uz[:80])


admin.site.register(ResearchSubscription)
