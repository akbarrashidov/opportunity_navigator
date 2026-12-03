"""Print a page exactly as the evidence check sees it, so manual researchers quote verifiable text.

  manage.py fetch_page URL                 # first 12k chars
  manage.py fetch_page URL --grep visa     # only sections containing the word(s)
"""
from django.core.management.base import BaseCommand

from apps.research import evidence


class Command(BaseCommand):
    help = "Show extracted page text (as used for verbatim-quote verification)."

    def add_arguments(self, parser):
        parser.add_argument("url")
        parser.add_argument("--grep", nargs="*", default=[])
        parser.add_argument("--offset", type=int, default=0)
        parser.add_argument("--chars", type=int, default=12000)

    def handle(self, url, grep, offset, chars, **opts):
        page = evidence.fetch_page(url)
        if not page.ok:
            self.stdout.write(f"ERROR: {page.error or 'no text'} (HTTP {page.status_code})")
            return
        self.stdout.write(f"# {url}  HTTP {page.status_code}  {len(page.text)} chars")
        if grep:
            words = [w.casefold() for w in grep]
            for h, t in page.sections:
                if any(w in t.casefold() or w in h.casefold() for w in words):
                    self.stdout.write(f"\n## {h}\n{t[:3000]}")
            return
        text = "\n".join(f"## {h}\n{t}" if h else t for h, t in page.sections)
        self.stdout.write(text[offset:offset + chars])
