# Opportunity Navigator — Phase 1

Grants/scholarships + country/university knowledge base for Uzbek students: research agents,
Django admin moderation, DRF API, and an aiogram Telegram bot.

## Run

```sh
cp .env.example .env        # set KEY=<OpenRouter key>, TELEGRAM_BOT_TOKEN, DJANGO_SECRET_KEY
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py bootstrap --countries DE,KR   # start small; omit --countries for all
docker compose exec web python manage.py llm_budget                  # spend so far / cap / balance
```

Admin: http://127.0.0.1:8002/admin/ · API: `/api/countries/`, `/api/universities/`, `/api/grants/`,
`/api/compare/?ids=1,2&attrs=rent_monthly`, `POST /api/match/`.

`AUTO_BOOTSTRAP=1` runs the (idempotent) bootstrap on every web start; it is off by default so a deploy
never spends money unexpectedly.

## Web platform (React)

- Landing: `index.html` (repo root) → served at `/`; its "Platformaga kirish" buttons open `/app/`.
- Platform: `frontend/` (Vite + React + react-router, styles mirror the landing page) → served at `/app/`.
  Pages: grants (filters + "profilimga mos"), countries, universities, detail pages with sourced facts,
  country comparison, AI chat (same tool agent as the bot, `POST /api/chat/`). Profile lives in the browser.
- nginx proxies `/api/` to the Django container (127.0.0.1:8002).
- Deploy after changes: `frontend/deploy.sh` (builds in a node:22 container, copies `dist/` and `index.html`).
- Dev: `cd frontend && npm install && npm run dev` (proxies `/api` to 127.0.0.1:8002).

## LLM and cost

All LLM calls go through OpenRouter (`apps/core/llm.py`), key from `KEY` in `.env`.

- Model: `anthropic/claude-haiku-5.5` for agents, consensus judge, refresh and Q&A (change via `RESEARCH_MODEL` / `ASSIST_MODEL`).
- Web search: OpenRouter `openrouter:web_search` server tool on Exa (`fast`, ~$0.007 per search).
  Pages are fetched by us (`fetch_page` tool) — free, and the agent quotes exactly the text the evidence check verifies.
- Hard cap `LLM_BUDGET_USD` (default 2.80): every request's `usage.cost` is logged in `LLMSpend`; when the cap
  (or a low OpenRouter balance) is hit, agents stop, the job is marked **paused**, missing attributes are *not*
  written as "not found", and `bootstrap` resumes them after you raise the cap.

## Pipeline

1. Entity created → `transaction.on_commit` → `enqueue_research` → N independent agents (Celery chord, queue `research`).
2. Each agent: web search (local language + English) → `fetch_page` → `submit_facts(source_url, quote, value…)`.
   Every submission is evidence-checked deterministically (`research/evidence.py`: our own fetch, normalized
   verbatim quote match, section heading + hashes). Stop = saturation (`SATURATION_SOURCES` consecutive sources with no new fact/corroboration).
3. `finalize_job` → consensus (`research/consensus.py`): numbers/dates/bools clustered deterministically, text by an LLM judge;
   one cluster with enough independent domains → approved (critical = ≥3 domains and ≥2 agents); several clusters → conflict queue;
   nothing → not_found. Fact + FactEvidence + SourceMap written; grant/country match columns synced.
4. Countries → discovery of universities and recurring grants (each item evidence-checked) → their own research.
5. Celery Beat: TTL refresh via SourceMap (plain HTTP + hash; only changed pages go to the LLM; lost sources → agent re-run),
   grant deadline roll-over, plan reminders.

Schema changes: edit an AttributeSchema in admin → a new version is published and only new/changed keys are re-researched.

## Tests

```sh
docker compose run --rm web python manage.py test apps
```
