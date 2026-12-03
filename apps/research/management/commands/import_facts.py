"""Import manually researched facts. Every source quote goes through the same deterministic
evidence check as agent output (we fetch the page ourselves); unverified sources are dropped.

JSON: a list of
  {"entity": "country", "iso2": "DE", "attribute": "student_work_hours",
   "value_uz": "...", "value": {"number_min": 20, "number_max": null, "unit": "h/week", "currency": null,
                                 "date": null, "items": null, "boolean": null, "value_text": "..."},
   "sources": [{"url": "...", "quote": "...", "language": "de"}]}

University / grant rows identify (and lazily create) the entity; it is only created once at least one
of its sources passes the evidence check:
  {"entity": "university", "iso2": "DE", "name": "Technical University of Munich", "name_uz": "...",
   "city": "Munich", "website": "https://www.tum.de", "attribute": "tuition", ...}
  {"entity": "grant", "iso2": "DE", "name": "DAAD ...", "provider": "DAAD", "website": "...",
   "university": "<university name in that country, optional>", "recurring": true, "attribute": "coverage", ...}

Status: approved when verified independent domains >= the attribute's min_sources (or >= 1 when
FACT_SINGLE_SOURCE_OK), else pending.
Existing approved facts are kept unless --overwrite. Research auto-trigger is disabled during import
(no paid agent jobs are queued for the new entities).
"""
import json

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.knowledge.models import AttributeSchema, City, Country, Grant, University, Fact, FactEvidence, FactRevision, FactStatus, SourceMap, ct_for
from apps.knowledge.services import sync_entity_from_fact
from apps.research import evidence

VALUE_KEYS = ["value_text", "number_min", "number_max", "unit", "currency", "date", "items", "boolean"]


class Command(BaseCommand):
    help = "Import manually researched, evidence-checked facts from JSON files."

    def add_arguments(self, parser):
        parser.add_argument("files", nargs="+")
        parser.add_argument("--overwrite", action="store_true", help="Also replace already approved facts.")

    def handle(self, files, overwrite, **opts):
        settings.RESEARCH_AUTO_TRIGGER = False
        stats = {"approved": 0, "pending": 0, "rejected": 0, "skipped": 0}
        for path in files:
            if path == "-":
                import sys

                rows = json.load(sys.stdin)
            else:
                with open(path, encoding="utf-8") as f:
                    rows = json.load(f)
            for row in rows:
                stats[self.import_row(row, overwrite)] += 1
        self.stdout.write(self.style.SUCCESS(str(stats)))

    def _entity(self, row, country, create):
        kind = row.get("entity", "country")
        if kind == "country":
            return country
        name = (row.get("name") or "").strip()[:255]
        if not name:
            return None
        if kind == "university":
            u = University.objects.filter(country=country, name__iexact=name).first()
            if u or not create:
                return u
            city = None
            if row.get("city"):
                city, _ = City.objects.get_or_create(country=country, name=row["city"].strip()[:255])
            return University.objects.create(country=country, city=city, name=name, name_uz=(row.get("name_uz") or "")[:255],
                                             website=(row.get("website") or "")[:500])
        if kind == "grant":
            g = Grant.objects.filter(country=country, name__iexact=name).first()
            if g and not g.university_id and row.get("university"):
                uni = University.objects.filter(country=country, name__iexact=row["university"].strip()).first()
                if uni:
                    g.university = uni
                    g.save(update_fields=["university", "updated_at"])
            if g or not create:
                return g
            uni = None
            if row.get("university"):
                uni = University.objects.filter(country=country, name__iexact=row["university"].strip()).first()
            return Grant.objects.create(country=country, university=uni, name=name, name_uz=(row.get("name_uz") or "")[:255],
                                        website=(row.get("website") or "")[:500], provider=(row.get("provider") or "")[:255],
                                        recurring=row.get("recurring", True) is not False)
        return None

    def import_row(self, row, overwrite):
        kind = row.get("entity", "country")
        label = f"{row.get('iso2')}/{row.get('name', '') + '/' if kind != 'country' else ''}{row.get('attribute')}"
        if kind not in ("country", "university", "grant"):
            self.stdout.write(f"SKIP {label}: unsupported entity")
            return "skipped"
        country = Country.objects.filter(iso2=(row.get("iso2") or "").upper()).first()
        schema = AttributeSchema.active(kind)
        attr = schema.attr(row.get("attribute", "")) if schema else None
        if not country or not attr or not row.get("value_uz"):
            self.stdout.write(f"SKIP {label}: unknown country/attribute or empty value")
            return "skipped"
        entity = self._entity(row, country, create=False)
        if kind != "country" and not row.get("name"):
            self.stdout.write(f"SKIP {label}: name required")
            return "skipped"
        existing = entity and Fact.objects.filter(content_type=ct_for(entity), object_id=entity.pk, attribute=row["attribute"]).first()
        if existing and existing.status == FactStatus.APPROVED and not overwrite:
            self.stdout.write(f"KEEP {label}: already approved")
            return "skipped"

        verified = []
        for s in row.get("sources", []):
            v = evidence.check(s.get("url", ""), s.get("quote", ""))
            if v.ok:
                verified.append((s, v))
            else:
                self.stdout.write(f"  ✗ {label} {s.get('url', '')[:80]}: {v.reason}")
        if not verified:
            self.stdout.write(f"REJECT {label}: no verified source")
            return "rejected"

        domains = {evidence.domain_of(s["url"]) for s, _ in verified}
        need = 1 if settings.FACT_SINGLE_SOURCE_OK else attr.get("min_sources", 1)
        status = FactStatus.APPROVED if len(domains) >= need else FactStatus.PENDING
        value = {k: (row.get("value") or {}).get(k) for k in VALUE_KEYS}
        value["value_text"] = value["value_text"] or row["value_uz"]
        first = verified[0][0]
        with transaction.atomic():
            entity = entity or self._entity(row, country, create=True)
            fact, _ = Fact.objects.get_or_create(content_type=ct_for(entity), object_id=entity.pk,
                                                 attribute=row["attribute"], defaults={"schema_version": schema.version})
            if fact.value_uz and fact.value_uz != row["value_uz"]:
                FactRevision.objects.create(fact=fact, value=fact.value, value_uz=fact.value_uz, source_url=fact.source_url,
                                            quote=fact.quote, status=fact.status, reason="manual import")
            fact.value, fact.value_uz = value, row["value_uz"]
            fact.source_url, fact.quote, fact.language = first["url"], first["quote"], first.get("language", "")
            fact.status, fact.schema_version, fact.alternatives = status, schema.version, []
            fact.confidence = min(1.0, 0.5 + 0.2 * len(domains))
            fact.verified_at, fact.embedding = timezone.now(), None
            fact.moderation_note = "manual research (Claude Code), quotes evidence-checked"
            fact.save()
            fact.evidence.all().delete()
            for s, v in verified:
                FactEvidence.objects.create(fact=fact, source_url=s["url"], domain=evidence.domain_of(s["url"]),
                                            quote=s["quote"], language=s.get("language", ""))
                SourceMap.objects.update_or_create(
                    content_type=fact.content_type, object_id=fact.object_id, attribute=fact.attribute, url=s["url"],
                    defaults=dict(section=v.section[:500], quote=s["quote"], page_hash=v.page_hash,
                                  section_hash=v.section_hash, last_checked_at=timezone.now(), failures=0))
            sync_entity_from_fact(fact)
        self.stdout.write(f"{'✓' if status == FactStatus.APPROVED else '…'} {label}: {status} ({len(domains)} domain)")
        return "approved" if status == FactStatus.APPROVED else "pending"
