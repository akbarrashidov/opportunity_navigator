# Brief: universities + grants (manual research, Claude Code)

Goal: fill the Opportunity Navigator DB (for Uzbek students going abroad) with **all universities worth
considering** and **all recurring scholarships/grants** for your assigned host countries. Every fact must be
backed by a verbatim quote from a page that our own fetcher can read — the importer re-fetches and rejects
anything that doesn't match.

Work dir: `/root/stipendiya`. Country facts already exist (don't touch them).

## Tools
- See a page exactly as the verifier sees it (quote ONLY from this output):
  `docker compose exec -T web python manage.py fetch_page URL [--grep word1 word2] [--offset N] [--chars N]`
  If it errors (403/JS-only/timeout), use another page (another official page, embassy, study-in portal, a
  university PDF, Wikipedia for founding/city facts only).
- Use WebSearch / WebFetch to find URLs, but quotes must come from `fetch_page` output. WebSearch has a
  shared quota that may run out — then navigate from official sites' own links (and Wikipedia).
- Import (repeat as often as you like; idempotent, approved facts are kept):
  `docker compose exec -T web python manage.py import_facts - < data/manual/<FILE>.json`
  Lines with ✗ / REJECT show failed quotes — fix them (re-check text with fetch_page) and re-import.
- **Never** run bootstrap, enqueue research, or start `worker-research` (paid LLM budget is exhausted).
  Never read or print `.env`.

## Country facts (only for countries that have none yet)
Rows with `"entity": "country", "iso2": "XX"` (no name). The 19 attributes are listed with their meaning in
`apps/knowledge/schema_defaults.py` (COUNTRY). ★ = critical (money / visa / work): student_work_hours,
part_time_wage, post_study_work_visa, residence_path, rent_monthly, food_monthly, transport_monthly,
monthly_cost_total (prefer the proof-of-funds amount from the immigration authority; number_max + currency),
tuition_range, visa_requirements_uz (for citizens of Uzbekistan), hidden_costs. Others: safety,
visa_refusal_reasons, language_requirements, healthcare_students, graduate_job_market,
top_universities_by_field, country_scholarships, uzbek_community. Use government / immigration / study-in
portals first. Do country facts FIRST, then universities, then grants.

## Which ones
- **Universities**: not a fixed number. Include every university that is a realistic, worthwhile option for
  an Uzbek applicant: strong national reputation/research output, English-taught programmes or an established
  international intake, scholarships/tuition waivers for internationals, or popular with Uzbek/Central Asian
  students. Typically ~10–15 for small countries, 20–40 for big ones, more for the US. Skip tiny/obscure ones.
- **Grants**: every recurring scholarship for which this country is the host and Uzbek citizens are or may
  be eligible: government programmes (e.g. DAAD, GKS, MEXT, CSC, Türkiye Bursları, Chevening, Fulbright,
  Stipendium Hungaricum, Polish NAWA, Russian quota…), large university-wide scholarships for internationals,
  major foundations. Large university scholarships can be grants with `"university": "<exact uni name>"`.

## JSON rows (one fact per row; a file is a JSON list)
```json
{"entity": "university", "iso2": "DE", "name": "Technical University of Munich", "name_uz": "Myunxen texnika universiteti",
 "city": "Munich", "website": "https://www.tum.de/en/",
 "attribute": "tuition",
 "value_uz": "Xalqaro (EI dan tashqari) talabalar uchun: bakalavr semestriga 2 000–3 000 EUR, magistratura 4 000–6 000 EUR.",
 "value": {"value_text": "English summary", "number_min": 4000, "number_max": 12000, "unit": "EUR/year",
           "currency": "EUR", "date": null, "items": null, "boolean": null},
 "sources": [{"url": "https://...", "quote": "verbatim text from fetch_page output", "language": "en"}]}
```
- Same `name`/`city`/`website` on every row of the same entity (official English name). The entity is created
  on the first row with a verified source. Import universities **before** grants that reference them.
- `value_uz`: clear Uzbek (Latin script), concrete numbers, currency, year/intake. All rows need value_uz.
- Quotes: copy contiguous text from fetch_page output; `...` may join two fragments of the same page. Keep
  quotes short but sufficient (one or two sentences). Language code = page language.
- Several sources from **different registered domains** raise confidence. Attributes marked ★ are critical:
  approved only with ≥3 domains, otherwise *pending* for moderators — still import them with 1–2 sources.

### University attributes
`official_website` (value_text = admissions URL) ·
**`world_ranking`** (number_min = rank in QS World University Rankings, latest year available; if not in QS use
THE, then ARWU; for a band like "501–510" number_min=501, number_max=510; value_text = "QS 2026"; value_uz e.g.
"QS 2026 reytingida 37-o'rin". Sources: the university's own "rankings" page, or its English Wikipedia article
(the rankings box/table) — quote the sentence/row with the number) ·
**`fields_offered`** (items ⊆ ["engineering","it","natural_sciences","medicine","business","social_sciences",
"humanities","law","education","arts","agriculture"] — fields with degree programmes open to internationals;
value_uz = the same fields in Uzbek) ·
**`programs`** (items = concrete programme names with level and language, e.g. "MSc Computer Science (EN)",
"BSc Mechanical Engineering (EN)"; 5–20 of the most relevant, English-taught first; value_uz lists them grouped
by level: "Bakalavr: …; Magistratura: …") ·
`tuition` ★ (money, per year, by level) · `dorm_cost` ★ (money per month) · `research_strengths` (list) ·
`university_scholarships` (list: name, coverage) · `admission_requirements` ·
`application_deadlines` ★ (date = next main deadline YYYY-MM-DD; value_uz lists all intakes).
Minimum per university: official_website, world_ranking (if ranked at all), fields_offered, programs, tuition,
admission_requirements, application_deadlines; add the rest when found.

### Grant attributes (these drive the bot's matching — fill them precisely)
- `provider`, `official_url` (value_text = URL)
- `coverage` ★ — `"items": ["full"]` (tuition + living stipend), `["partial"]`, or `["tuition"]` (tuition only)
- `amount` ★ — money (monthly stipend or total) with currency
- `eligible_levels` — `"items"` ⊆ `["bachelor","master","phd","short"]`
- `eligible_fields` — `"items"` ⊆ `["engineering","it","natural_sciences","medicine","business","social_sciences","humanities","law","education","arts","agriculture"]`; `[]` if all fields
- `open_to_uzbek` ★ — `"boolean": true/false` (quote a country list, "all countries", or the Uzbek call)
- `min_gpa` — number_min only if the source states it on a convertible scale; give the 5-point value and explain in value_uz
- `min_ielts` — number_min (IELTS or stated equivalent)
- `deadline` ★ — `"date": "YYYY-MM-DD"` of the next (or most recent, if next not announced) deadline; value_uz
  says if it recurs yearly and which month
- `required_documents` (list), `selection_process`

## Report back
When done: per country, number of universities and grants created, facts approved/pending/rejected, and any
notable gaps. Keep the final report short.
