"""Demo users for presentations / load testing. Every row is flagged is_demo=True: the bot never messages them,
admin shows a DEMO badge, and `--delete` removes them all.

  manage.py seed_demo_users --count 120
  manage.py seed_demo_users --delete

Safety: telegram_id/chat_id are negative (no real Telegram account has one) and phones use +998 00…,
an operator code that does not exist in Uzbekistan, so no record can point at a real person.
"""
import datetime as dt
import random
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.knowledge.models import FIELD_KEYS, Country, Grant
from apps.students.models import Plan, PlanStep, StudentProfile

MALE = ["Aziz", "Bobur", "Jasur", "Sardor", "Doniyor", "Javohir", "Otabek", "Shoxrux", "Sherzod", "Ulug'bek", "Abdulloh",
        "Islom", "Asadbek", "Diyorbek", "Jahongir", "Behruz", "Firdavs", "Muhammadali", "Nodirbek", "Ravshan", "Sanjar",
        "Temur", "Xurshid", "Zafar", "Akmal", "Bekzod", "Eldor", "Ilhom", "Komil", "Mirjalol", "Oybek", "Rustam", "Samandar",
        "Shohjahon", "Umid", "Yusuf", "Ziyodulla", "Alisher", "Farrux", "Kamron"]
FEMALE = ["Madina", "Malika", "Nilufar", "Dilnoza", "Shahzoda", "Sevara", "Gulnoza", "Kamola", "Mohinur", "Zarina", "Mubina",
          "Nodira", "Laylo", "Feruza", "Dildora", "Munisa", "Sabina", "Hilola", "Gulshoda", "Nigora", "Ruxshona", "Shaxnoza",
          "Yulduz", "Zuhra", "Aziza", "Barno", "Charos", "Durdona", "Iroda", "Maftuna"]
SURNAMES = ["Karimov", "Rahimov", "Toshmatov", "Yusupov", "Abdullayev", "Ergashev", "Xolmatov", "Nazarov", "Saidov", "Qodirov",
            "Mirzayev", "Raximov", "Ismoilov", "Jo'rayev", "Sobirov", "Haydarov", "Usmonov", "Aliyev", "Tursunov", "Sultonov",
            "Nurmatov", "Hamidov", "Ortiqov", "Rasulov", "Murodov", "Fayzullayev", "Bozorov", "Normatov", "Ahmedov", "Valiyev",
            "Islomov", "Zokirov", "Mahmudov", "Shukurov", "Olimov"]
POPULAR = {"KR": 9, "DE": 8, "TR": 8, "CN": 7, "GB": 6, "US": 6, "JP": 6, "HU": 5, "PL": 5, "IT": 5, "MY": 4, "RU": 4,
           "KZ": 3, "AE": 3, "CA": 3, "CZ": 2, "LT": 2, "LV": 2, "FR": 2, "NL": 2, "SG": 2, "SA": 2, "AU": 2}
LEVELS = [("bachelor", 40), ("master", 45), ("phd", 10), ("short", 5)]
FIELDS_W = {"it": 22, "business": 16, "engineering": 15, "medicine": 10, "social_sciences": 8, "natural_sciences": 6,
            "law": 5, "education": 5, "humanities": 5, "arts": 4, "agriculture": 4}


def pick(rng, weighted):
    items, weights = zip(*weighted)
    return rng.choices(items, weights=weights)[0]


class Command(BaseCommand):
    help = "Create (or --delete) clearly flagged demo users."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=120)
        parser.add_argument("--seed", type=int, default=2026)
        parser.add_argument("--delete", action="store_true")

    def handle(self, count, seed, delete, **opts):
        settings.RESEARCH_AUTO_TRIGGER = False
        if delete:
            n = StudentProfile.objects.filter(is_demo=True).delete()[0]
            self.stdout.write(self.style.SUCCESS(f"deleted {n} demo rows"))
            return
        rng = random.Random(seed)
        countries = {c.iso2: c for c in Country.objects.all()}
        pool = [(iso, w) for iso, w in POPULAR.items() if iso in countries] + \
               [(iso, 1) for iso in countries if iso not in POPULAR]
        grants = list(Grant.objects.exclude(open_to_uzbek=False).filter(next_deadline__isnull=False))
        now = timezone.now()
        start = -(StudentProfile.objects.filter(is_demo=True).count() + 1_000_000)
        made = 0
        with transaction.atomic():
            for i in range(count):
                female = rng.random() < 0.45
                first = rng.choice(FEMALE if female else MALE)
                last = rng.choice(SURNAMES) + ("a" if female else "")
                tid = start - i
                # join date: last ~120 days, skewed towards recent (growth curve)
                joined = now - dt.timedelta(days=120 * (rng.random() ** 1.6), hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
                level = pick(rng, LEVELS)
                field = pick(rng, list(FIELDS_W.items()))
                p = StudentProfile.objects.create(
                    telegram_id=tid, chat_id=tid, is_demo=True, onboarded=rng.random() > 0.08,
                    full_name=f"{first} {last}", username=f"{first.lower().replace(chr(39), '')}_{rng.randint(10, 9999)}",
                    phone=f"+99800{rng.randint(1000000, 9999999)}", phone_verified_at=joined,
                    level=level, field=field if field in FIELD_KEYS else "",
                    gpa=Decimal(str(round(rng.uniform(3.4, 5.0), 2))) if rng.random() > 0.15 else None,
                    ielts=Decimal(str(rng.choice([5.0, 5.5, 5.5, 6.0, 6.0, 6.5, 6.5, 7.0, 7.5]))) if rng.random() > 0.35 else None,
                    budget_usd_month=rng.choice([300, 400, 500, 600, 700, 800, 1000, 1200, 1500]) if rng.random() > 0.25 else None,
                )
                chosen = set()
                for _ in range(rng.choice([1, 1, 2, 2, 3, 4])):
                    chosen.add(pick(rng, pool))
                p.preferred_countries.set([countries[c] for c in chosen])
                coins = 0
                if grants and rng.random() < 0.3:  # some users built a plan and did part of it
                    g = rng.choice(grants)
                    plan = Plan.objects.create(profile=p, grant=g, deadline=g.next_deadline, generated_by="template")
                    steps = []
                    for key, title, days in settings.PLAN_TEMPLATE:
                        due = max(joined.date(), g.next_deadline - dt.timedelta(days=days))
                        done = due < now.date() and rng.random() < 0.7
                        steps.append(PlanStep(plan=plan, key=key, title=title, due_date=due, done=done,
                                              done_at=now if done else None))
                        coins += 10 if done else 0
                    PlanStep.objects.bulk_create(steps)
                StudentProfile.objects.filter(pk=p.pk).update(created_at=joined, updated_at=joined, coins=coins)
                made += 1
        self.stdout.write(self.style.SUCCESS(
            f"created {made} demo users (total demo: {StudentProfile.objects.filter(is_demo=True).count()}, "
            f"real: {StudentProfile.objects.filter(is_demo=False).count()})"))
