from django.db import models

from apps.knowledge.models import FIELDS, Country, Grant, Level


class StudentProfile(models.Model):
    telegram_id = models.BigIntegerField(unique=True)
    chat_id = models.BigIntegerField()
    full_name = models.CharField(max_length=255, blank=True)
    username = models.CharField(max_length=64, blank=True)
    phone = models.CharField(max_length=32, blank=True, help_text="Telegram orqali tasdiqlangan raqam")
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    level = models.CharField(max_length=16, choices=Level.choices, blank=True)
    field = models.CharField(max_length=32, choices=FIELDS, blank=True)
    gpa = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True, help_text="5 ballik shkala")
    ielts = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    budget_usd_month = models.PositiveIntegerField(null=True, blank=True)
    preferred_countries = models.ManyToManyField(Country, blank=True)
    onboarded = models.BooleanField(default=False)
    coins = models.PositiveIntegerField(default=0)
    is_demo = models.BooleanField(default=False, db_index=True,
                                  help_text="Demo foydalanuvchi (seed_demo_users): xabar yuborilmaydi, haqiqiy statistikaga kirmaydi")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Talaba profili"
        verbose_name_plural = "Talaba profillari"

    def __str__(self):
        return self.full_name or str(self.telegram_id)


class Plan(models.Model):
    profile = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name="plans")
    grant = models.ForeignKey(Grant, on_delete=models.CASCADE)
    deadline = models.DateField()
    feasible = models.BooleanField(null=True, blank=True, help_text="LLM: can the student make this cycle's deadline?")
    assessment = models.TextField(blank=True, help_text="LLM's honest assessment (Uzbek)")
    generated_by = models.CharField(max_length=16, blank=True, default="template")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Reja"
        verbose_name_plural = "Rejalar"
        constraints = [models.UniqueConstraint(fields=["profile", "grant"], name="uniq_plan")]


class PlanStep(models.Model):
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="steps")
    key = models.CharField(max_length=32)
    title = models.CharField(max_length=255)
    due_date = models.DateField()
    description = models.TextField(blank=True)
    hours = models.PositiveSmallIntegerField(null=True, blank=True)
    coins = models.PositiveSmallIntegerField(default=10)
    done = models.BooleanField(default=False)
    done_at = models.DateTimeField(null=True, blank=True)
    reminded_at = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["due_date"]


class WebLogin(models.Model):
    """Website login via the Telegram bot: the site opens t.me/<bot>?start=login_<token>, the bot confirms."""
    token = models.CharField(max_length=48, unique=True)
    profile = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, null=True, blank=True)
    session_key = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)


class WebSession(models.Model):
    key = models.CharField(max_length=64, unique=True)
    profile = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name="web_sessions")
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)


class CoinTx(models.Model):
    """Coin ledger: + for completed plan steps, − for purchases (extra AI limit)."""
    profile = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name="coin_txs")
    amount = models.IntegerField()
    reason = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
