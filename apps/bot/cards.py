"""Text rendering for bot cards (presentation only; data comes from knowledge/students services)."""
from html import escape

from apps.knowledge.models import AttributeSchema, Country, Fact, FactStatus, Grant, University
from apps.knowledge.services import compare, facts_for

MAX_LEN = 3900


HIDDEN = {"official_website", "official_url", "provider"}  # the website is in the card header


def _fact_line(f: Fact, label: str, owner) -> str:
    src = f' <a href="{escape(f.source_url, quote=True)}">↗</a>' if f.source_url else ""
    return f"• <b>{escape(label)}</b>: {escape(f.value_uz)}{src}"


def entity_card(entity, keys: list[str] | None = None, include_inherited=False) -> list[str]:
    """Card as a list of message chunks (Telegram 4096-char limit)."""
    schema = AttributeSchema.active(entity.ENTITY_TYPE)
    facts = facts_for(entity, include_inherited=include_inherited)
    labels = {}
    for e in [entity] + entity.ancestors():
        s = AttributeSchema.active(e.ENTITY_TYPE)
        if s:
            for a in s.attributes:
                labels.setdefault(a["key"], a["label_uz"])
    order = keys or ([a["key"] for a in schema.attributes] if schema else [])
    c = entity.country_obj()
    head = f"{flag(c.iso2) if c else ''} <b>{escape(str(entity))}</b>".strip()
    if entity.website:
        head += f'\n🔗 <a href="{escape(entity.website, quote=True)}">Rasmiy sayt</a>'
    lines = [head, ""]
    for k in order:
        f = facts.get(k)
        if f and k not in HIDDEN:
            lines.append(_fact_line(f, labels.get(k, k), entity))
            lines.append("")
    return chunk("\n".join(lines).strip())


def chunk(text: str) -> list[str]:
    out, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > MAX_LEN:
            out.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        out.append(cur)
    return out


def flag(iso2: str | None) -> str:
    """Emoji flag (Telegram renders these on every platform)."""
    if not iso2 or len(iso2) != 2:
        return "🌐"
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in iso2.upper())


def grant_short(g: Grant) -> str:
    return f"{flag(g.country.iso2 if g.country_id else None)} {g}"


COMPARE_GROUPS = {
    "cost": ("💰 Xarajatlar", ["rent_monthly", "food_monthly", "transport_monthly", "monthly_cost_total", "tuition_range", "hidden_costs"]),
    "work": ("💼 Ish va viza", ["student_work_hours", "part_time_wage", "post_study_work_visa", "residence_path", "visa_requirements_uz"]),
    "life": ("🏙 Hayot", ["safety", "healthcare_students", "language_requirements", "uzbek_community"]),
}


def comparison_text(countries: list[Country], group: str) -> list[str]:
    title, keys = COMPARE_GROUPS[group]
    lines = [f"<b>{title}</b>: " + " | ".join(escape(str(c)) for c in countries), ""]
    for row in compare(countries, keys):
        lines.append(f"<b>{escape(row['label'])}</b>")
        for c, f in zip(countries, row["cells"]):
            val = escape(f.value_uz) if f else "<i>ma'lumot yo'q</i>"
            src = f" (<a href=\"{escape(f.source_url, quote=True)}\">manba</a>, {f.verified_at:%d.%m.%Y})" if f and f.verified_at else ""
            lines.append(f"  {escape(str(c))}: {val}{src}")
        lines.append("")
    return chunk("\n".join(lines))


PAGE = 25


def university_list(country: Country, page: int = 0) -> tuple[list[University], bool]:
    qs = list(country.universities.all().order_by("name")[page * PAGE:(page + 1) * PAGE + 1])
    return qs[:PAGE], len(qs) > PAGE


def grant_list(country_id: int, page: int = 0) -> tuple[list[Grant], bool]:
    from django.db.models import F

    qs = list(Grant.objects.filter(country_id=country_id).exclude(open_to_uzbek=False).select_related("country")
              .order_by(F("next_deadline").asc(nulls_last=True), "name")[page * PAGE:(page + 1) * PAGE + 1])
    return qs[:PAGE], len(qs) > PAGE
