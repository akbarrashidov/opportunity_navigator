import datetime as dt
from decimal import Decimal

from django.test import TestCase, override_settings

from apps.knowledge.models import Country, Grant

from .models import StudentProfile
from .services import create_plan, due_reminders, matched_grants


@override_settings(RESEARCH_AUTO_TRIGGER=False)
class MatchingTests(TestCase):
    def setUp(self):
        self.today = dt.date(2026, 11, 27)
        self.de = Country.objects.create(iso2="DE", name="Germany", monthly_cost_usd=Decimal("1070"))
        self.tr = Country.objects.create(iso2="TR", name="Turkey", monthly_cost_usd=Decimal("450"))
        mk = lambda **kw: Grant.objects.create(**{"next_deadline": self.today + dt.timedelta(days=120), **kw})
        self.daad = mk(name="DAAD", country=self.de, levels=["master"], coverage="full", min_ielts=Decimal("6.5"))
        self.turkiye = mk(name="Türkiye Burslari", country=self.tr, levels=["bachelor", "master"], coverage="full")
        self.partial_de = mk(name="DE partial", country=self.de, coverage="partial")
        self.expired = mk(name="Old", country=self.tr, next_deadline=self.today - dt.timedelta(days=1))
        self.closed = mk(name="Not for UZ", country=self.tr, open_to_uzbek=False)
        self.it_only = mk(name="IT only", country=self.tr, fields_of_study=["it"])
        self.gpa_high = mk(name="High GPA", country=self.tr, min_gpa=Decimal("4.8"))
        self.p = StudentProfile.objects.create(telegram_id=1, chat_id=1, level="master", field="business",
                                               gpa=Decimal("4.5"), ielts=Decimal("6.0"), budget_usd_month=600)

    def names(self):
        return [g.name for g in matched_grants(self.p, self.today)]

    def test_rules(self):
        # DAAD needs IELTS 6.5; DE partial excluded by budget; expired/closed/IT/high-GPA excluded
        self.assertEqual(self.names(), ["Türkiye Burslari"])
        self.p.ielts = Decimal("7.0")
        self.assertEqual(self.names(), ["DAAD", "Türkiye Burslari"])  # full coverage first, then by deadline/name

    def test_preferred_countries(self):
        self.p.ielts = Decimal("7.0")
        self.p.preferred_countries.set([self.de])
        self.assertEqual(self.names(), ["DAAD"])

    def test_backward_plan(self):
        from unittest import mock

        with mock.patch("apps.students.planner.build_llm_plan", side_effect=RuntimeError("llm down")):
            plan = create_plan(self.p, self.daad, self.today)  # falls back to the template
        self.assertEqual(plan.generated_by, "template")
        keys = [s.key for s in plan.steps.all()]
        self.assertEqual(keys[0], "ielts")  # 6.0 < 6.5 so IELTS step kept
        self.assertEqual(plan.steps.get(key="submit").due_date, self.daad.next_deadline - dt.timedelta(days=7))
        self.p.ielts = Decimal("7.0")
        plan = create_plan(self.p, self.daad, self.today)
        self.assertNotIn("ielts", [s.key for s in plan.steps.all()])
        self.assertEqual(due_reminders(self.today).count(), 0)
        self.assertGreater(due_reminders(self.daad.next_deadline).count(), 0)

    def test_recurring_deadline(self):
        g = Grant(deadline_month=1, deadline_day=31)
        self.assertEqual(g.compute_next_deadline(self.today), dt.date(2027, 1, 31))
        g = Grant(deadline_month=2, deadline_day=30)
        self.assertEqual(g.compute_next_deadline(self.today), dt.date(2027, 2, 28))


class ScoreTests(TestCase):
    def test_fit_score_orders_and_explains(self):
        import datetime as dt
        from decimal import Decimal

        from apps.knowledge.models import Country, Grant
        from apps.students.models import StudentProfile
        from apps.students.services import score_grant

        with self.settings(RESEARCH_AUTO_TRIGGER=False):
            de = Country.objects.create(iso2="DE", name="Germany", languages=["de"], monthly_cost_usd=Decimal("1100"))
            good = Grant.objects.create(country=de, name="Good", coverage="full", levels=["master"], min_ielts=Decimal("6.0"),
                                        open_to_uzbek=True, next_deadline=dt.date(2027, 3, 1))
            vague = Grant.objects.create(country=de, name="Vague")
        p = StudentProfile(level="master", field="it", ielts=Decimal("6.5"), budget_usd_month=800)
        today = dt.date(2026, 12, 1)
        g, v = score_grant(p, good, {"DE"}, today), score_grant(p, vague, set(), today)
        self.assertGreater(g["score"], v["score"])
        self.assertGreaterEqual(g["score"], 80)
        self.assertIn("To'liq qoplaydi", g["reasons"])
        self.assertTrue(any("IELTS yetarli" in r for r in g["reasons"]))
        self.assertGreater(v["score"], 0)                       # unknown data never scores negative
        p2 = StudentProfile(level="master")
        self.assertIn("IELTS 6 kerak", score_grant(p2, good, set(), today)["warnings"][0].replace(".0", ""))


class LlmPlanAndCoinsTests(TestCase):
    def setUp(self):
        with self.settings(RESEARCH_AUTO_TRIGGER=False):
            self.de = Country.objects.create(iso2="DE", name="Germany", languages=["de"])
            self.g = Grant.objects.create(country=self.de, name="DAAD", next_deadline=dt.date(2027, 3, 1))
        self.p = StudentProfile.objects.create(telegram_id=1, chat_id=1, level="master")
        self.today = dt.date(2026, 12, 1)

    def test_llm_plan_dates_clamped_and_coins(self):
        from unittest import mock

        from .services import buy_extra_limit, set_step_done

        fake = {"feasible": False, "assessment_uz": "IELTS uchun vaqt yetmaydi.", "target_deadline": "2028-03-01",
                "steps": [{"title": "IELTS", "description": "d", "due_date": "2020-01-01", "hours": 40},
                          {"title": "Xatlar", "description": "d", "due_date": "2027-06-01", "hours": 4},
                          {"title": "Topshirish", "description": "d", "due_date": "2030-01-01", "hours": 2}]}
        with mock.patch("apps.core.llm.json_call", return_value=(fake, 1200)):
            plan = create_plan(self.p, self.g, self.today)
        self.assertEqual(plan.generated_by, "llm")
        self.assertFalse(plan.feasible)
        self.assertEqual(plan.deadline, dt.date(2028, 3, 1))
        dates = [s.due_date for s in plan.steps.all()]
        self.assertEqual(dates[0], self.today)                       # past date clamped to today
        self.assertEqual(dates[-1], dt.date(2028, 3, 1))             # beyond target clamped
        first = plan.steps.first()
        step, delta = set_step_done(self.p, first.pk, True)
        self.assertGreater(delta, 0)
        self.assertEqual(self.p.coins, delta)
        self.assertEqual(set_step_done(self.p, first.pk, True)[1], 0)  # no double reward
        ok, _ = buy_extra_limit(self.p)                               # not enough coins yet
        self.assertFalse(ok)


class ApiWithAdminCookieTests(TestCase):
    """Regression: a browser logged into /admin/ must not get 403 'CSRF Failed' from the web-app API."""

    def test_post_api_with_admin_session_cookie(self):
        from django.contrib.auth.models import User
        from django.test import Client

        c = Client(enforce_csrf_checks=True)
        c.force_login(User.objects.create_user("adm", password="x", is_staff=True))
        r = c.post("/api/auth/start/", data="{}", content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        r = c.post("/api/match/", data='{"level": "master"}', content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(c.post("/api/auth/logout/", data="{}", content_type="application/json").status_code, 200)
        # admin itself keeps Django's CSRF protection
        self.assertEqual(c.post("/admin/logout/").status_code, 403)
