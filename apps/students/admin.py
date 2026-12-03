from django.contrib import admin

from .models import Plan, PlanStep, StudentProfile


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ["__str__", "level", "field", "gpa", "ielts", "budget_usd_month", "created_at"]
    list_filter = ["level", "field"]


class PlanStepInline(admin.TabularInline):
    model = PlanStep
    extra = 0


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ["profile", "grant", "deadline"]
    inlines = [PlanStepInline]
