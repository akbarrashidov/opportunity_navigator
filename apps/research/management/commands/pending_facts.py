"""List pending facts (evidence-checked but < min_sources independent domains) for manual corroboration.

  manage.py pending_facts --entity grant --limit 50
  manage.py pending_facts --entity country --countries DE,GB
Each line: entity_type | iso2 | entity name | attribute | value_uz | value (JSON) | existing sources (JSON).
"""
import json

from django.core.management.base import BaseCommand

from apps.knowledge.models import Fact, FactStatus


class Command(BaseCommand):
    help = "Pending facts with their current sources."

    def add_arguments(self, parser):
        parser.add_argument("--entity", default="", help="country | university | grant")
        parser.add_argument("--countries", default="")
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument("--offset", type=int, default=0)

    def handle(self, entity, countries, limit, offset, **opts):
        qs = Fact.objects.filter(status=FactStatus.PENDING).select_related("content_type").prefetch_related("evidence").order_by("id")
        if entity:
            qs = qs.filter(content_type__model=entity)
        wanted = {c.strip().upper() for c in countries.split(",") if c.strip()}
        n = 0
        for f in qs:
            e = f.entity
            c = e.country_obj() if e else None
            if wanted and (not c or c.iso2 not in wanted):
                continue
            n += 1
            if n <= offset:
                continue
            if n > offset + limit:
                break
            srcs = [{"url": ev.source_url, "quote": ev.quote[:200]} for ev in f.evidence.all()]
            self.stdout.write(f"{f.content_type.model}\t{c.iso2 if c else ''}\t{e.name}\t{f.attribute}\t{f.value_uz}\t{json.dumps(f.value, ensure_ascii=False)}\t{json.dumps(srcs, ensure_ascii=False)}")
        self.stdout.write(f"# total pending matching: {qs.count() if not wanted else '(filtered)'}")
