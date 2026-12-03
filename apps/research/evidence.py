"""Deterministic evidence check (no LLM).

We fetch the page ourselves, extract its text, and accept a candidate value only if its
verbatim quote occurs in that text. We also record the section heading the quote sits under
and hashes of the page and section, which the refresh job later compares.
"""
import hashlib
import io
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import timedelta

import httpx
import tldextract
from bs4 import BeautifulSoup, NavigableString, Tag
from django.conf import settings
from django.utils import timezone

from apps.knowledge.models import FetchedPage

log = logging.getLogger(__name__)
_tld = tldextract.TLDExtract(suffix_list_urls=())  # bundled public-suffix snapshot; no network
_HEADINGS = {"h1", "h2", "h3", "h4"}
_SKIP = {"script", "style", "noscript", "template", "svg"}
_QUOTE_CHARS = str.maketrans({"’": "'", "‘": "'", "`": "'", "´": "'", "“": '"', "”": '"', "„": '"', "«": '"', "»": '"',
                              "–": "-", "—": "-", "‑": "-", "−": "-", " ": " ", " ": " ", " ": " "})
_ZERO_WIDTH = re.compile(r"[​-‍﻿­]")
_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(_QUOTE_CHARS)
    text = _ZERO_WIDTH.sub("", text).casefold()
    return _WS.sub(" ", text).strip()


def _nospace(text: str) -> str:
    return _WS.sub("", text)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def domain_of(url: str) -> str:
    ext = _tld(url)
    return ext.top_domain_under_public_suffix or ext.domain or url


@dataclass
class Page:
    url: str
    status_code: int | None
    text: str
    sections: list  # [[heading, text], ...]
    page_hash: str
    error: str = ""

    @property
    def ok(self):
        return not self.error and bool(self.text)


def _html_sections(html: str) -> list[list[str]]:
    soup = BeautifulSoup(html, "lxml")
    root = soup.body or soup
    sections = [["", []]]
    for el in root.descendants:
        if isinstance(el, Tag) and el.name in _HEADINGS:
            sections.append([el.get_text(" ", strip=True)[:500], []])
        elif isinstance(el, NavigableString) and not isinstance(el.parent, type(None)):
            if el.parent.name in _SKIP or any(p.name in _SKIP for p in el.parents if isinstance(p, Tag)):
                continue
            s = str(el).strip()
            if s:
                sections[-1][1].append(s)
    title = soup.title.get_text(strip=True) if soup.title else ""
    out = [[h, " ".join(parts)] for h, parts in sections if parts]
    if title:
        out.insert(0, ["<title>", title])
    return out


def _pdf_sections(data: bytes) -> list[list[str]]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return [[f"page {i + 1}", p.extract_text() or ""] for i, p in enumerate(reader.pages)]


def fetch_page(url: str, max_age: timedelta | None = timedelta(hours=12)) -> Page:
    """Fetch and extract a page, reusing our cached copy if it is younger than max_age."""
    cached = FetchedPage.objects.filter(url=url).first()
    if cached and max_age is not None and timezone.now() - cached.fetched_at < max_age:
        return Page(url, cached.status_code, cached.text, cached.sections, cached.page_hash, cached.error)

    status, sections, error = None, [], ""
    try:
        with httpx.Client(follow_redirects=True, timeout=30, headers={"User-Agent": settings.HTTP_USER_AGENT}) as c:
            r = c.get(url)
        status = r.status_code
        if r.status_code >= 400:
            error = f"HTTP {r.status_code}"
        else:
            ctype = r.headers.get("content-type", "").lower()
            if "pdf" in ctype or url.lower().endswith(".pdf"):
                sections = _pdf_sections(r.content)
            elif "html" in ctype or "xml" in ctype or not ctype:
                sections = _html_sections(r.text)
            elif ctype.startswith("text/"):
                sections = [["", r.text]]
            else:
                error = f"unsupported content-type {ctype[:60]}"
    except Exception as e:  # network errors, parser errors
        error = f"{type(e).__name__}: {e}"[:250]

    text = "\n".join(t for _, t in sections)
    page_hash = sha(normalize(text)) if text else ""
    FetchedPage.objects.update_or_create(
        url=url,
        defaults=dict(status_code=status, text=text, sections=sections, page_hash=page_hash, fetched_at=timezone.now(), error=error),
    )
    if not error and not text.strip():
        error = "empty page text (JS-rendered?)"
    return Page(url, status, text, sections, page_hash, error)


def _contains(haystack: str, needle: str) -> bool:
    h, n = normalize(haystack), normalize(needle)
    return n in h or _nospace(n) in _nospace(h)


def find_quote(page: Page, quote: str) -> tuple[bool, str, str]:
    """Return (found, section_heading, section_hash). Quotes with '...' must match piecewise, in order."""
    parts = [p for p in re.split(r"\s*(?:\.\.\.|…)\s*", quote) if p.strip()]
    if not parts:
        return False, "", ""
    min_len = settings.EVIDENCE_MIN_QUOTE_CHARS
    if any(len(normalize(p)) < min_len for p in parts):
        return False, "", ""
    full = normalize(page.text)
    pos = 0
    for p in parts:
        np_ = normalize(p)
        idx = full.find(np_, pos)
        if idx < 0:
            if not _contains(page.text, p):
                return False, "", ""
        else:
            pos = idx + len(np_)
    for heading, text in page.sections:
        if _contains(text, parts[0]):
            return True, heading, sha(normalize(text))
    return True, "", page.page_hash


@dataclass
class Verdict:
    ok: bool
    reason: str = ""
    section: str = ""
    page_hash: str = ""
    section_hash: str = ""


def check(url: str, quote: str) -> Verdict:
    if not url.startswith(("http://", "https://")):
        return Verdict(False, "source_url must be http(s)")
    if len(normalize(quote)) < settings.EVIDENCE_MIN_QUOTE_CHARS:
        return Verdict(False, f"quote shorter than {settings.EVIDENCE_MIN_QUOTE_CHARS} chars")
    page = fetch_page(url)
    if not page.ok:
        return Verdict(False, f"could not fetch page ourselves: {page.error or 'no text'}")
    found, section, section_hash = find_quote(page, quote)
    if not found:
        return Verdict(False, "quote not found verbatim in page text", page_hash=page.page_hash)
    return Verdict(True, section=section, page_hash=page.page_hash, section_hash=section_hash)
