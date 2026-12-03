import datetime as dt
import json
from types import SimpleNamespace as NS
from unittest import mock

import httpx
from django.conf import settings
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.knowledge.models import AttributeSchema, Country, Fact, FactStatus, Grant, SourceMap, ct_for
from apps.knowledge.services import coverage_counts, load_default_schemas

from . import evidence
from .agent import ResearchSession, run_tool_loop
from .consensus import run_consensus
from .models import AgentRun, Candidate, JobReason, ResearchJob
from .refresh import refresh_fact

PAGES = {
    "https://www.make-it-in-germany.com/students": """
        <html><head><title>Working while studying</title><script>var x="ignore me";</script></head><body>
        <h2>Student jobs</h2><p>International students may work 140 full days or 280 half days per year.</p>
        <h2>Blocked account</h2><p>You need a blocked account with €11,904 per year (€992 per month).</p>
        </body></html>""",
    "https://daad.de/en/costs": "<html><body><h3>Kosten</h3><p>Students need around 992 euros a month to cover living costs.</p></body></html>",
}


def transport(request):
    url = str(request.url)
    if url in PAGES:
        return httpx.Response(200, html=PAGES[url])
    return httpx.Response(404, text="gone")


_RealClient = httpx.Client


def patched_client(**kw):
    return _RealClient(transport=httpx.MockTransport(transport), **{k: v for k, v in kw.items() if k != "timeout"})


@override_settings(RESEARCH_AUTO_TRIGGER=False)
class Base(TestCase):
    def setUp(self):
        credit = mock.patch("apps.core.llm.remaining_credit", return_value=None)  # no live balance check
        credit.start()
        self.addCleanup(credit.stop)
        self.p = mock.patch.object(evidence.httpx, "Client", side_effect=patched_client)
        self.p.start()
        self.addCleanup(self.p.stop)
        load_default_schemas()
        self.de = Country.objects.create(iso2="DE", name="Germany", name_uz="Germaniya", languages=["de"])
        self.schema = AttributeSchema.active("country")

    def job(self, attrs, n_agents=3):
        job = ResearchJob.objects.create(content_type=ct_for(self.de), object_id=self.de.pk, attributes=attrs,
                                         schema_version=self.schema.version, reason=JobReason.CREATED)
        runs = [AgentRun.objects.create(job=job, agent_index=i, model="test") for i in range(n_agents)]
        return job, runs


class EvidenceTests(Base):
    def test_quote_found_with_whitespace_and_quote_variants(self):
        v = evidence.check("https://www.make-it-in-germany.com/students",
                           "International   students may work 140 full days or 280 half days per year")
        self.assertTrue(v.ok)
        self.assertEqual(v.section, "Student jobs")
        self.assertTrue(v.section_hash)

    def test_quote_not_on_page_rejected(self):
        v = evidence.check("https://www.make-it-in-germany.com/students", "Students may work 20 hours per week")
        self.assertFalse(v.ok)
        self.assertIn("not found", v.reason)

    def test_script_text_is_not_evidence(self):
        self.assertFalse(evidence.check("https://www.make-it-in-germany.com/students", 'var x="ignore me";').ok)

    def test_ellipsis_fragments_in_order(self):
        q = "You need a blocked account ... (€992 per month)"
        self.assertTrue(evidence.check("https://www.make-it-in-germany.com/students", q).ok)

    def test_dead_page(self):
        v = evidence.check("https://example.org/missing", "anything long enough here")
        self.assertFalse(v.ok)
        self.assertIn("HTTP 404", v.reason)

    def test_domain(self):
        self.assertEqual(evidence.domain_of("https://sub.daad.de/x"), "daad.de")


def fact_in(attr, quote, **v):
    base = dict(attribute=attr, value_text="x", value_uz="x", number_min=None, number_max=None, unit=None,
                currency=None, date=None, items=None, boolean=None, quote=quote, confidence=0.9)
    base.update(v)
    return base


class SessionTests(Base):
    @override_settings(SATURATION_SOURCES=2)
    def test_saturation_counts_sources_without_new_facts(self):
        job, runs = self.job(["monthly_cost_total"], 1)
        s = ResearchSession(runs[0], self.schema, ["monthly_cost_total"])
        good = {"source_url": "https://daad.de/en/costs", "source_language": "en",
                "facts": [fact_in("monthly_cost_total", "around 992 euros a month", number_min=992, currency="EUR")]}
        out, err, stop = s.handle("submit_facts", good)
        self.assertFalse(err)
        self.assertFalse(stop)
        self.assertTrue(json.loads(out)["new_information"])
        # same value, same domain → nothing new (1), empty page → nothing new (2) → saturated
        _, _, stop = s.handle("submit_facts", good)
        self.assertFalse(stop)
        _, _, stop = s.handle("submit_facts", {"source_url": "https://daad.de/en/costs", "source_language": "en", "facts": []})
        self.assertTrue(stop)
        self.assertEqual(Candidate.objects.filter(verified=True).count(), 2)

    def test_bad_quote_rejected_and_reported(self):
        job, runs = self.job(["monthly_cost_total"], 1)
        s = ResearchSession(runs[0], self.schema, ["monthly_cost_total"])
        out, _, _ = s.handle("submit_facts", {"source_url": "https://daad.de/en/costs", "source_language": "en",
                                              "facts": [fact_in("monthly_cost_total", "students need 1200 euros monthly")]})
        r = json.loads(out)["results"][0]
        self.assertFalse(r["accepted"])
        self.assertFalse(Candidate.objects.get().verified)

    def test_invalid_input(self):
        job, runs = self.job(["safety"], 1)
        s = ResearchSession(runs[0], self.schema, ["safety"])
        out, err, _ = s.handle("submit_facts", {"facts": "nope"})
        self.assertTrue(err)


def resp(content=None, tool_calls=None, finish="stop"):
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = [{"id": i, "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
                             for i, n, a in tool_calls]
        finish = "tool_calls"
    return {"choices": [{"message": msg, "finish_reason": finish}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.001}}


class LoopTests(Base):
    def run_with(self, responses, handle, nudge=lambda: None):
        calls = []
        it = iter(responses)

        def chat(messages, **kw):
            calls.append({**kw, "messages": [dict(m) for m in messages]})
            return next(it)

        with mock.patch("apps.core.llm.chat", side_effect=chat):
            return run_tool_loop("sys", "user", [], handle, nudge_text=nudge), calls

    def test_fetch_tool_nudge_end(self):
        handled = []

        def handle(name, inp):
            handled.append((name, inp))
            return "ok", False, False

        nudges = iter(["keep going", None])
        res, calls = self.run_with([
            resp(tool_calls=[("f1", "fetch_page", {"url": "https://daad.de/en/costs", "offset": 0}),
                             ("s1", "submit_facts", {"source_url": "https://daad.de/en/costs", "facts": []})]),
            resp("done"),
            resp("really done"),
        ], handle, lambda: next(nudges))
        self.assertEqual(res.stop_reason, "end_turn")
        self.assertAlmostEqual(res.cost_usd, 0.003)
        self.assertEqual([h[0] for h in handled], ["submit_facts"])  # fetch_page handled by the loop itself
        last = calls[-1]["messages"]
        self.assertEqual([m["role"] for m in last], ["system", "user", "assistant", "tool", "tool", "assistant", "user"])
        page = json.loads(last[3]["content"])
        self.assertIn("992 euros a month", page["text"])  # agent sees our own extraction
        tool_types = [t.get("type") for t in calls[0]["tools"]]
        self.assertEqual(tool_types[0], "openrouter:web_search")

    def test_saturation_stops_immediately(self):
        res, calls = self.run_with([resp(tool_calls=[("t", "submit_facts", {})])], lambda n, i: ("x", False, True))
        self.assertEqual(res.stop_reason, "saturation")
        self.assertEqual(len(calls), 1)

    def test_budget_stop(self):
        from apps.core import llm

        with mock.patch("apps.core.llm.chat", side_effect=llm.BudgetExceeded("cap")):
            res = run_tool_loop("s", "u", [], lambda n, i: ("", False, False))
        self.assertEqual(res.stop_reason, "budget")


@override_settings(FACT_SINGLE_SOURCE_OK=False)  # strict mode: critical facts need ≥3 domains
class ConsensusTests(Base):
    def cand(self, run, attr, url, quote, value_uz="v", **value):
        base = {"value_text": value_uz, "number_min": None, "number_max": None, "currency": None, "date": None,
                "items": None, "boolean": None}
        base.update(value)
        return Candidate.objects.create(run=run, attribute=attr, value=base, value_uz=value_uz, source_url=url,
                                        domain=evidence.domain_of(url), quote=quote, verified=True, confidence=0.9)

    def test_rules(self):
        job, (a, b, c) = self.job(["monthly_cost_total", "student_work_hours", "safety", "rent_monthly"])
        # critical, 3 agents, 3 domains, agreeing numbers within tolerance → approved
        self.cand(a, "monthly_cost_total", "https://daad.de/a", "q", "992 EUR", number_min=992, currency="EUR")
        self.cand(b, "monthly_cost_total", "https://make-it-in-germany.com/b", "q", "992 EUR", number_min=992, currency="EUR")
        self.cand(c, "monthly_cost_total", "https://auswaertiges-amt.de/c", "q", "1000 EUR", number_min=1000, currency="EUR")
        # critical, disagreeing numbers → conflict
        self.cand(a, "student_work_hours", "https://daad.de/w", "q", "20", number_min=20, unit="h/week")
        self.cand(b, "student_work_hours", "https://bamf.de/w", "q", "40", number_min=40, unit="h/week")
        # critical, single domain → pending (needs ≥3 sources)
        self.cand(a, "rent_monthly", "https://daad.de/r", "q", "400 EUR", number_min=400, currency="EUR")
        # nothing for safety → not_found
        counts = run_consensus(job)
        f = {x.attribute: x for x in Fact.objects.all()}
        self.assertEqual(f["monthly_cost_total"].status, FactStatus.APPROVED)
        self.assertEqual(f["monthly_cost_total"].evidence.count(), 3)
        self.assertEqual(SourceMap.objects.filter(attribute="monthly_cost_total").count(), 3)
        self.assertEqual(f["student_work_hours"].status, FactStatus.CONFLICT)
        self.assertEqual(len(f["student_work_hours"].alternatives), 2)
        self.assertEqual(f["rent_monthly"].status, FactStatus.PENDING)
        self.assertEqual(f["safety"].status, FactStatus.NOT_FOUND)
        self.assertEqual(counts, {"approved": 1, "conflict": 1, "pending": 1, "not_found": 1})
        self.de.refresh_from_db()
        self.assertEqual(float(self.de.monthly_cost_usd), round(992 * 1.08, 2))  # synced for matching
        cc = coverage_counts(self.de)
        self.assertEqual((cc["filled"], cc["conflict"], cc["not_found"]), (1, 1, 1))

    def test_budget_truncated_run_leaves_keys_open(self):
        job, (a, b, c) = self.job(["safety", "uzbek_community"])
        AgentRun.objects.filter(pk=a.pk).update(stop_reason="budget")
        counts = run_consensus(job)
        self.assertEqual(counts, {"skipped_budget": 2})
        self.assertFalse(Fact.objects.exists())

    def test_text_values_use_llm_judge(self):
        job, (a, b, c) = self.job(["safety"])
        x = self.cand(a, "safety", "https://a.de/1", "q", "xavfsiz")
        y = self.cand(b, "safety", "https://b.de/1", "q", "juda xavfsiz")
        with mock.patch("apps.core.llm.json_call", return_value={"groups": [{"candidate_ids": [x.id, y.id], "merged_value_uz": "Xavfsiz davlat"}]}):
            run_consensus(job)
        f = Fact.objects.get(attribute="safety")
        self.assertEqual((f.status, f.value_uz), (FactStatus.APPROVED, "Xavfsiz davlat"))


class RefreshTests(Base):
    def make_fact(self, url, quote):
        v = evidence.check(url, quote)
        f = Fact.objects.create(content_type=ct_for(self.de), object_id=self.de.pk, attribute="monthly_cost_total",
                                value={"number_min": 992, "currency": "EUR"}, value_uz="992 EUR", source_url=url, quote=quote,
                                status=FactStatus.APPROVED, verified_at=timezone.now() - dt.timedelta(days=400))
        SourceMap.objects.create(content_type=f.content_type, object_id=f.object_id, attribute=f.attribute, url=url,
                                 quote=quote, section=v.section, page_hash=v.page_hash, section_hash=v.section_hash)
        return f

    def test_unchanged_page_restamps_without_llm(self):
        f = self.make_fact("https://daad.de/en/costs", "around 992 euros a month")
        with mock.patch("apps.core.llm.json_call") as j:
            self.assertEqual(refresh_fact(f), "unchanged")
            j.assert_not_called()
        f.refresh_from_db()
        self.assertGreater(f.verified_at, timezone.now() - dt.timedelta(minutes=1))

    def test_changed_page_goes_to_llm(self):
        f = self.make_fact("https://daad.de/en/costs", "around 992 euros a month")
        PAGES["https://daad.de/en/costs"] = "<html><body><h3>Kosten</h3><p>Students need around 1,091 euros a month now.</p></body></html>"
        self.addCleanup(PAGES.__setitem__, "https://daad.de/en/costs",
                        "<html><body><h3>Kosten</h3><p>Students need around 992 euros a month to cover living costs.</p></body></html>")
        out = {"present": True, "value_text": "1091 EUR", "value_uz": "oyiga 1091 yevro", "number_min": 1091, "number_max": None,
               "unit": None, "currency": "EUR", "date": None, "items": None, "boolean": None, "quote": "around 1,091 euros a month now"}
        with mock.patch("apps.core.llm.json_call", return_value=out):
            self.assertEqual(refresh_fact(f), "updated")
        f.refresh_from_db()
        self.assertEqual(f.value_uz, "oyiga 1091 yevro")
        self.assertEqual(f.status, FactStatus.PENDING)  # critical attr changed from one page → moderator
        self.assertEqual(f.revisions.count(), 1)

    def test_gone_source_after_two_failures(self):
        f = self.make_fact("https://daad.de/en/costs", "around 992 euros a month")
        SourceMap.objects.update(url="https://example.org/missing")
        self.assertEqual(refresh_fact(f), "unchanged")  # first failure tolerated
        self.assertEqual(refresh_fact(f), "lost")
        f.refresh_from_db()
        self.assertEqual(f.status, FactStatus.STALE)


class SchemaTests(Base):
    def test_changed_keys(self):
        cur = AttributeSchema.active("country")
        attrs = [dict(a) for a in cur.attributes]
        attrs[0]["description"] += " (updated)"
        attrs.append({"key": "climate", "label_uz": "Iqlim", "description": "Climate", "value_type": "text",
                      "options": [], "ttl_days": 365, "critical": False, "min_sources": 1})
        from apps.knowledge.services import publish_schema_version

        new = publish_schema_version(cur, attrs)
        self.assertEqual(new.changed_keys_since(cur), [attrs[0]["key"], "climate"])
        self.assertEqual(AttributeSchema.active("country").version, cur.version + 1)

    def test_enqueue_reuses_open_job(self):
        from apps.research import tasks

        with mock.patch.object(tasks, "chord") as ch, self.captureOnCommitCallbacks(execute=True):
            j1 = tasks.enqueue_research("country", self.de.pk, ["safety", "uzbek_community"])
            j2 = tasks.enqueue_research("country", self.de.pk, ["safety"], subscriber_chat_id=42)
        self.assertEqual(j1.pk, j2.pk)
        self.assertEqual(ch.call_count, 1)
        self.assertEqual(j1.runs.count(), settings.AGENTS_PER_OBJECT)
        self.assertEqual(j1.subscriptions.get().chat_id, 42)


@override_settings(FACT_SINGLE_SOURCE_OK=False)
class GrantSyncTests(Base):
    def test_deadline_and_levels_sync(self):
        g = Grant.objects.create(country=self.de, name="DAAD EPOS")
        job = ResearchJob.objects.create(content_type=ct_for(g), object_id=g.pk, attributes=["deadline", "eligible_levels"],
                                         schema_version=AttributeSchema.active("grant").version, reason=JobReason.CREATED)
        r = AgentRun.objects.create(job=job, agent_index=0, model="t")
        AgentRun.objects.create(job=job, agent_index=1, model="t")
        nxt = timezone.localdate() + dt.timedelta(days=100)
        for i, url in enumerate(["https://daad.de/e", "https://www2.daad.de/e", "https://studyingermany.de/e"]):
            Candidate.objects.create(run=r, attribute="deadline", value={"date": nxt.isoformat()}, value_uz=f"{nxt}",
                                     source_url=url, domain=evidence.domain_of(url), quote="q", verified=True)
        Candidate.objects.create(run=r, attribute="eligible_levels", value={"items": ["master", "phd"]}, value_uz="magistr, PhD",
                                 source_url="https://daad.de/e", domain="daad.de", quote="q", verified=True)
        with mock.patch("apps.core.llm.json_call"):
            run_consensus(job)
        g.refresh_from_db()
        self.assertEqual(g.levels, ["master", "phd"])
        # deadline is critical: 2 independent domains (daad.de twice) < 3 → pending, but still used for matching
        self.assertEqual(Fact.objects.get(attribute="deadline").status, FactStatus.PENDING)
        self.assertEqual(g.next_deadline, nxt)


class SingleSourceModeTests(Base):
    def test_one_source_approves_critical_fact(self):
        g = Grant.objects.create(country=self.de, name="DAAD X")
        job = ResearchJob.objects.create(content_type=ct_for(g), object_id=g.pk, attributes=["deadline"],
                                         schema_version=AttributeSchema.active("grant").version, reason=JobReason.CREATED)
        r = AgentRun.objects.create(job=job, agent_index=0, model="t")
        nxt = timezone.localdate() + dt.timedelta(days=100)
        Candidate.objects.create(run=r, attribute="deadline", value={"date": nxt.isoformat()}, value_uz=f"{nxt}",
                                 source_url="https://daad.de/e", domain="daad.de", quote="q", verified=True)
        with override_settings(FACT_SINGLE_SOURCE_OK=True), mock.patch("apps.core.llm.json_call"):
            run_consensus(job)
        self.assertEqual(Fact.objects.get(attribute="deadline").status, FactStatus.APPROVED)
