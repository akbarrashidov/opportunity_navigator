"""Per-country discovery of top universities and recurring scholarships.

Each discovered item must come with a page URL + verbatim quote naming it (same deterministic
evidence check as facts), so the agent cannot invent universities or grants. Creating the
objects triggers their own research jobs through the post_save signal.
"""
import json
import logging

import pydantic
from django.conf import settings
from django.db import IntegrityError, transaction

from apps.knowledge.models import FIELDS, Country, Grant, University

from . import evidence
from .agent import LANG_NAMES, fn_tool, run_tool_loop

log = logging.getLogger(__name__)

SYSTEM = """You discover entities for Opportunity Navigator, a platform for students from Uzbekistan. \
Use web_search to find pages and fetch_page to read them, in the country's local language(s) and English. Report items with the \
report_items tool in batches as you confirm them; each item needs a page URL and a verbatim quote from that page \
that names the item (copied exactly, original language). Prefer official sources. For university research \
strength use open data (OpenAlex, ROR, Wikidata, the university's own pages) — never copy QS/THE ranking tables. \
Never invent items. When the list is complete, call report_items with done=true."""


def _tool(kind: str) -> dict:
    if kind == "university":
        item_props = {
            "name": {"type": "string", "description": "Official English name."},
            "name_local": {"type": "string"},
            "website": {"type": "string"},
            "city": {"type": "string"},
            "fields": {"type": "array", "items": {"type": "string", "enum": [k for k, _ in FIELDS]}},
            "ror_id": {"type": ["string", "null"]},
            "openalex_id": {"type": ["string", "null"]},
            "source_url": {"type": "string"},
            "quote": {"type": "string"},
        }
    else:
        item_props = {
            "name": {"type": "string", "description": "Official scholarship name (English if one exists)."},
            "provider": {"type": "string"},
            "website": {"type": "string", "description": "Official scholarship page."},
            "university_name": {"type": ["string", "null"], "description": "If the scholarship belongs to one university."},
            "recurring": {"type": "boolean", "description": "Offered every year."},
            "source_url": {"type": "string"},
            "quote": {"type": "string"},
        }
    return fn_tool(
        "report_items",
        "Report confirmed items (each with a verbatim quote from the fetch_page text of source_url). Set done=true when finished.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["items", "done"],
            "properties": {
                "items": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                       "required": list(item_props), "properties": item_props}},
                "done": {"type": "boolean"},
            },
        },
    )


class _Collector:
    def __init__(self, country: Country, kind: str, limit: int):
        self.country, self.kind, self.limit = country, kind, limit
        self.created, self.rejected = [], []

    def handle(self, name, raw):
        if name != "report_items":
            return f"Unknown tool {name}", True, False
        try:
            items, done = list(raw["items"]), bool(raw["done"])
        except (KeyError, TypeError) as e:
            return f"INVALID_INPUT: {e}", True, False
        report = []
        for it in items:
            if len(self.created) >= self.limit:
                break
            v = evidence.check(it.get("source_url", ""), it.get("quote", ""))
            if not v.ok:
                self.rejected.append(it.get("name"))
                report.append({"name": it.get("name"), "accepted": False, "reason": v.reason})
                continue
            obj = self._create(it)
            report.append({"name": it.get("name"), "accepted": obj is not None,
                           "reason": "created" if obj else "already known"})
        full = len(self.created) >= self.limit
        body = {"results": report, "created_so_far": len(self.created), "limit": self.limit}
        return json.dumps(body, ensure_ascii=False), False, done or full

    def _create(self, it):
        try:
            with transaction.atomic():
                if self.kind == "university":
                    if University.objects.filter(country=self.country, name__iexact=it["name"]).exists():
                        return None
                    city = None
                    if it.get("city"):
                        city, _ = self.country.cities.get_or_create(name=it["city"].strip()[:255])
                    obj = University.objects.create(
                        country=self.country, city=city, name=it["name"][:255], website=it.get("website", "")[:500],
                        ror_id=(it.get("ror_id") or "")[:64], openalex_id=(it.get("openalex_id") or "")[:64],
                        discovered_for_fields=it.get("fields") or [],
                    )
                else:
                    if Grant.objects.filter(country=self.country, name__iexact=it["name"]).exists():
                        return None
                    uni = None
                    if it.get("university_name"):
                        uni = University.objects.filter(country=self.country, name__iexact=it["university_name"]).first()
                    obj = Grant.objects.create(
                        country=self.country, university=uni, name=it["name"][:255], provider=it.get("provider", "")[:255],
                        website=it.get("website", "")[:500], recurring=bool(it.get("recurring", True)),
                    )
        except IntegrityError:
            return None
        self.created.append(obj.pk)
        return obj


def discover(country: Country, kind: str) -> dict:
    limit = settings.DISCOVERY_UNIVERSITIES_PER_COUNTRY if kind == "university" else settings.DISCOVERY_GRANTS_PER_COUNTRY
    langs = ", ".join(dict.fromkeys([LANG_NAMES.get(c, c) for c in country.languages] + ["English"]))
    if kind == "university":
        task = (f"Find the top {limit} universities in {country.name} for international students, covering these "
                f"fields: {', '.join(label for _, label in FIELDS)} (field keys in the tool enum). Prefer strong research "
                "output (OpenAlex/ROR) and programmes open to international applicants. Include ROR / OpenAlex ids when found.")
    else:
        task = (f"Find up to {limit} recurring scholarships for studying in {country.name} that international students "
                "— ideally explicitly citizens of Uzbekistan — can apply to: government, university and foundation "
                "scholarships (full or partial). Skip one-off or expired programmes.")
    collector = _Collector(country, kind, limit)
    user = f"Country: {country.name}\nSearch languages: {langs}\nTask: {task}"
    res = run_tool_loop(SYSTEM, user, [_tool(kind)], collector.handle, max_nudges=0, purpose="discovery")
    return {"kind": kind, "created": len(collector.created), "rejected": len(collector.rejected), "stop": res.stop_reason,
            "input_tokens": res.input_tokens, "output_tokens": res.output_tokens, "cost_usd": round(res.cost_usd, 4)}
