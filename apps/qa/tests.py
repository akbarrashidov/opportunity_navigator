from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.knowledge.models import Country, Fact, FactStatus, University, ct_for
from apps.knowledge.services import load_default_schemas
from apps.research.models import ResearchJob

from . import services
from .models import QACache


@override_settings(VOYAGE_API_KEY="", CHATBOT_LLM_URL="")
class QATests(TestCase):
    def setUp(self):
        credit = mock.patch("apps.core.llm.remaining_credit", return_value=None)  # no live balance check
        credit.start()
        self.addCleanup(credit.stop)
        load_default_schemas()
        with override_settings(RESEARCH_AUTO_TRIGGER=False):
            self.de = Country.objects.create(iso2="DE", name="Germany", name_uz="Germaniya", languages=["de"])
        self.f = Fact.objects.create(content_type=ct_for(self.de), object_id=self.de.pk, attribute="student_work_hours",
                                     value_uz="Yiliga 140 to'liq kun", source_url="https://daad.de", quote="q",
                                     status=FactStatus.APPROVED, verified_at=timezone.now())

    def out(self, **kw):
        return {"answer_uz": "Yiliga 140 kun [F%d]" % self.f.pk, "used_fact_ids": [self.f.pk], "sufficient": True, "missing": [], **kw}

    def test_answer_uses_entity_facts_and_caches(self):
        with mock.patch("apps.core.llm.json_call", return_value=self.out()) as j:
            a = services.answer("Germaniyada talaba qancha ishlay oladi?")
            self.assertIn(f"[F{self.f.pk}]", j.call_args.args[1])  # fact passed as context
        self.assertEqual(a.facts, [self.f])
        with mock.patch("apps.core.llm.json_call") as j:
            b = services.answer("Germaniyada talaba qancha ishlay oladi?")
            j.assert_not_called()
        self.assertTrue(b.cached)
        # fact changes → cache entry invalid
        self.f.value_uz = "Haftasiga 20 soat"
        self.f.save()
        with mock.patch("apps.core.llm.json_call", return_value=self.out()) as j:
            self.assertFalse(services.answer("Germaniyada talaba qancha ishlay oladi?").cached)
        self.assertEqual(QACache.objects.count(), 1)

    def test_missing_triggers_on_demand_research(self):
        missing = [{"entity_type": "university", "entity_name": "TU Munich", "country_name": "Germany",
                    "country_iso2": "DE", "attribute_key": "dorm_cost"}]
        with mock.patch("apps.core.llm.json_call", return_value=self.out(sufficient=False, missing=missing)), \
                mock.patch("apps.research.tasks.chord"):
            with self.captureOnCommitCallbacks(execute=True):
                a = services.answer("TU Munich yotoqxonasi qancha?", chat_id=777)
        u = University.objects.get(name="TU Munich")
        self.assertEqual(a.researching, ["TU Munich · Yotoqxona narxi"])
        job = ResearchJob.objects.get(object_id=u.pk, content_type__model="university")
        self.assertIn("dorm_cost", job.attributes)
        self.assertEqual(job.subscriptions.get().chat_id, 777)
        self.assertEqual(QACache.objects.count(), 0)  # incomplete answers are not cached


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "lim"}},
                   CHAT_TOKENS_PER_DAY=1000)
class LimitTests(TestCase):
    def test_daily_token_limit_per_student(self):
        from apps.qa import limits

        self.assertTrue(limits.check("p1").ok)
        self.assertTrue(limits.record_tokens("p1", 999).ok)        # still under 1000
        self.assertFalse(limits.record_tokens("p1", 5).ok)         # budget used up
        self.assertFalse(limits.check("p1").ok)
        self.assertTrue(limits.check("p2").ok)                     # other students unaffected
        self.assertEqual(limits.tokens_today("p1"), 1004)
