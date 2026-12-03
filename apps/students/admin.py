from django.contrib import admin
from django.db.models import Count

from .models import CoinTx, Plan, PlanStep, StudentProfile


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ["full_name", "phone", "level", "field", "ielts", "coins", "plans_n", "created_at"]
    list_filter = ["level", "field", "onboarded", "preferred_countries"]
    search_fields = ["full_name", "username", "phone"]
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_plans=Count("plans"))

    @admin.display(description="Rejalar", ordering="_plans")
    def plans_n(self, p):
        return p._plans

    def changelist_view(self, request, extra_context=None):
        total = StudentProfile.objects.count()
        extra_context = {**(extra_context or {}), "title": (
            f"Foydalanuvchilar — jami: {total} (to'liq profil: {StudentProfile.objects.filter(onboarded=True).count()})")}
        return super().changelist_view(request, extra_context)


class PlanStepInline(admin.TabularInline):
    model = PlanStep
    extra = 0


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ["profile", "grant", "deadline", "feasible", "generated_by"]
    list_filter = ["feasible", "generated_by"]
    inlines = [PlanStepInline]


@admin.register(CoinTx)
class CoinTxAdmin(admin.ModelAdmin):
    list_display = ["profile", "amount", "reason", "created_at"]
