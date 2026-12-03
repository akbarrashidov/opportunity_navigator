from django.contrib import admin
from django.db.models import Count
from django.utils.html import format_html

from .models import CoinTx, Plan, PlanStep, StudentProfile


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ["name_col", "phone", "level", "field", "ielts", "coins", "plans_n", "created_at"]
    list_filter = ["is_demo", "level", "field", "onboarded", "preferred_countries"]
    search_fields = ["full_name", "username", "phone"]
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_plans=Count("plans"))

    @admin.display(description="Foydalanuvchi", ordering="full_name")
    def name_col(self, p):
        if p.is_demo:
            return format_html('{} <span style="background:#fdf3e1;color:#8a5a12;border-radius:6px;padding:1px 6px;font-size:11px">DEMO</span>', p)
        return str(p)

    @admin.display(description="Rejalar", ordering="_plans")
    def plans_n(self, p):
        return p._plans

    def changelist_view(self, request, extra_context=None):
        real = StudentProfile.objects.filter(is_demo=False)
        extra_context = {**(extra_context or {}), "title": (
            f"Foydalanuvchilar — haqiqiy: {real.count()} (to'liq profil: {real.filter(onboarded=True).count()}), "
            f"demo: {StudentProfile.objects.filter(is_demo=True).count()}")}
        return super().changelist_view(request, extra_context)


class PlanStepInline(admin.TabularInline):
    model = PlanStep
    extra = 0


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ["profile", "grant", "deadline", "feasible", "generated_by"]
    list_filter = ["profile__is_demo", "feasible", "generated_by"]
    inlines = [PlanStepInline]


@admin.register(CoinTx)
class CoinTxAdmin(admin.ModelAdmin):
    list_display = ["profile", "amount", "reason", "created_at"]
    list_filter = ["profile__is_demo"]
