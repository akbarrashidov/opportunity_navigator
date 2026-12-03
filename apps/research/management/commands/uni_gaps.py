"""List universities missing given attributes (for manual research batches).

  manage.py uni_gaps --countries DE,GB --attrs world_ranking,fields_offered,programs
"""
from django.core.management.base import BaseCommand

from apps.knowledge.models import Fact, FactStatus, University, ct_for


class Command(BaseCommand):
    help = "Universities that lack the given attributes (approved or pending)."

    def add_arguments(self, parser):
        parser.add_argument("--countries", default="")
        parser.add_argument("--attrs", default="world_ranking,fields_offered,programs")

    def handle(self, countries, attrs, **opts):
        keys = [a for a in attrs.split(",") if a]
        qs = University.objects.select_related("country").order_by("country__iso2", "name")
        if countries:
            qs = qs.filter(country__iso2__in=[c.strip().upper() for c in countries.split(",")])
        ct = ct_for(University)
        have = {}
        for oid, attr in Fact.objects.filter(content_type=ct, attribute__in=keys,
                                             status__in=[FactStatus.APPROVED, FactStatus.PENDING]).values_list("object_id", "attribute"):
            have.setdefault(oid, set()).add(attr)
        n = 0
        for u in qs:
            miss = [k for k in keys if k not in have.get(u.pk, set())]
            if miss:
                n += 1
                self.stdout.write(f"{u.country.iso2}\t{u.name}\t{u.website}\tmissing: {','.join(miss)}")
        self.stdout.write(f"# {n} universities with gaps")
