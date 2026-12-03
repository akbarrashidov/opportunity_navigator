"""Research agent: a tool loop over OpenRouter Chat Completions.

Tools: OpenRouter's server-side `openrouter:web_search` (Exa), our own `fetch_page` (we fetch and
extract the page ourselves, so the agent quotes exactly the text our evidence check verifies), and
`submit_facts`. Every submission is evidence-checked immediately (deterministic), so the agent learns
which quotes failed and can fix them. Stop criterion = saturation: N consecutive submitted sources
that add no new verified fact (or new independent corroboration).
"""
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Callable

import pydantic
from django.conf import settings
from django.utils import timezone

from apps.core import llm
from apps.knowledge.models import AttributeSchema

from . import evidence
from .models import AgentRun, Candidate, JobStatus

log = logging.getLogger(__name__)

LANG_NAMES = {"ko": "Korean", "de": "German", "tr": "Turkish", "ru": "Russian", "zh": "Chinese", "ja": "Japanese",
              "en": "English", "it": "Italian", "pl": "Polish", "hu": "Hungarian", "ms": "Malay", "cs": "Czech",
              "lv": "Latvian", "lt": "Lithuanian"}
# Older tool results beyond this many characters of history get collapsed to keep each turn cheap.
HISTORY_CHAR_BUDGET = 240_000


def fn_tool(name, description, parameters) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


FETCH_TOOL = fn_tool(
    "fetch_page",
    "Fetch a web page (HTML or PDF) and return its extracted text, in chunks. Quote ONLY from text returned here.",
    {"type": "object", "additionalProperties": False, "required": ["url", "offset"],
     "properties": {"url": {"type": "string"},
                    "offset": {"type": "integer", "description": "Character offset; 0 first, then next_offset."}}},
)


def fetch_page_tool(url: str, offset: int = 0) -> str:
    page = evidence.fetch_page(url)
    if not page.ok:
        return json.dumps({"url": url, "error": page.error or "no text"})
    text = "\n".join(f"## {h}\n{t}" if h else t for h, t in page.sections)
    offset = max(0, int(offset or 0))
    chunk = text[offset: offset + settings.FETCH_CHUNK_CHARS]
    nxt = offset + len(chunk)
    return json.dumps({"url": url, "total_chars": len(text), "offset": offset,
                       "next_offset": nxt if nxt < len(text) else None, "text": chunk}, ensure_ascii=False)


# --------------------------------------------------------------------------- generic loop
@dataclass
class LoopResult:
    stop_reason: str
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    searches: int = 0


def _compact_history(messages):
    """Collapse the oldest tool results once the history grows past the budget (keeps the last 6 intact)."""
    tool_idx = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    size = sum(len(m.get("content") or "") for m in messages if isinstance(m.get("content"), str))
    for i in tool_idx[:-6]:
        if size <= HISTORY_CHAR_BUDGET:
            break
        c = messages[i]["content"]
        if len(c) > 400:
            messages[i]["content"] = c[:300] + " …[older tool output trimmed]"
            size -= len(c) - len(messages[i]["content"])


def run_tool_loop(system: str, user: str, custom_tools: list[dict],
                  handle: Callable[[str, dict], tuple[str, bool, bool]],
                  max_nudges: int = 2, nudge_text: Callable[[], str | None] = lambda: None,
                  on_turn: Callable[[LoopResult], None] = lambda r: None, purpose="research") -> LoopResult:
    """Drive the loop until the handler says stop, or the model ends and no nudge applies.

    handle(tool_name, input) -> (result_text, is_error, stop_now); fetch_page is handled here.
    nudge_text() -> a follow-up user message when the model ends its turn too early, or None.
    """
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    tools = [settings.WEB_SEARCH_TOOL, FETCH_TOOL] + custom_tools
    res, nudges, session, note = LoopResult("running"), 0, uuid.uuid4().hex, ""
    while res.turns < settings.AGENT_MAX_TURNS:
        res.turns += 1
        try:
            data = llm.chat(messages, model=settings.RESEARCH_MODEL, tools=tools, max_tokens=16000,
                            reasoning_effort=settings.RESEARCH_REASONING, purpose=purpose, session_id=session,
                            max_tool_calls=settings.SEARCHES_PER_TURN if tools[0] is settings.WEB_SEARCH_TOOL else None)
        except llm.BudgetExceeded:
            res.stop_reason = "budget"
            return res
        u = data.get("usage") or {}
        res.input_tokens += u.get("prompt_tokens") or 0
        res.output_tokens += u.get("completion_tokens") or 0
        res.cost_usd += float(u.get("cost") or 0)
        res.searches += int((u.get("server_tool_use_details") or {}).get("web_search_requests") or 0)
        if res.searches >= settings.AGENT_MAX_SEARCHES and tools[0] is settings.WEB_SEARCH_TOOL:
            tools = tools[1:]  # search budget used: continue with fetch_page on known/official URLs only
            note = ("NOTE: web search limit reached. Continue with fetch_page on URLs you already know (official "
                    "sites, links inside fetched pages); submit every page you read. ")
        on_turn(res)
        choice = data["choices"][0]
        msg = choice["message"]
        # Append the assistant turn as returned (keeps reasoning_details for providers that need them).
        messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls", "reasoning_details")})
        calls = msg.get("tool_calls") or []
        if calls:
            stop = False
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError as e:
                    text, is_err, stop_now = f"INVALID_JSON: {e}", True, False
                else:
                    if name == "fetch_page":
                        text, is_err, stop_now = fetch_page_tool(args.get("url", ""), args.get("offset", 0)), False, False
                    else:
                        text, is_err, stop_now = handle(name, args)
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": note + ("ERROR: " if is_err else "") + text})
                note = ""
                stop = stop or stop_now
            if stop:
                res.stop_reason = "saturation"
                return res
            _compact_history(messages)
            continue
        if choice.get("finish_reason") == "length":
            res.stop_reason = "max_tokens"
            return res
        nudge = nudge_text() if nudges < max_nudges else None
        if not nudge:
            res.stop_reason = "end_turn"
            return res
        nudges += 1
        messages.append({"role": "user", "content": nudge})
    res.stop_reason = "max_turns"
    return res


# --------------------------------------------------------------------------- submit_facts tool
def _nullable(t):
    return {"type": [t, "null"]}


def submit_facts_tool(attribute_keys: list[str]) -> dict:
    return fn_tool(
        "submit_facts",
        (
            "Report what ONE source page says. Call it once for every page you read, even if it had nothing "
            "useful (then facts=[]). Each fact's quote must be copied verbatim from that page's text, in the "
            "page's original language; we fetch the page and reject any quote not found in it."
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["source_url", "source_language", "facts"],
            "properties": {
                "source_url": {"type": "string", "description": "Exact URL of the page the quotes come from."},
                "source_language": {"type": "string", "description": "ISO 639-1 language of the page."},
                "facts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["attribute", "value_text", "value_uz", "number_min", "number_max", "unit",
                                     "currency", "date", "items", "boolean", "quote", "confidence"],
                        "properties": {
                            "attribute": {"type": "string", "enum": attribute_keys},
                            "value_text": {"type": "string", "description": "Concise normalized value in English."},
                            "value_uz": {"type": "string", "description": "The same value written in Uzbek (Latin script)."},
                            "number_min": _nullable("number"),
                            "number_max": _nullable("number"),
                            "unit": _nullable("string"),
                            "currency": _nullable("string"),
                            "date": {"type": ["string", "null"], "description": "YYYY-MM-DD for date attributes."},
                            "items": {"type": ["array", "null"], "items": {"type": "string"}},
                            "boolean": _nullable("boolean"),
                            "quote": {"type": "string", "description": "Verbatim sentence(s) from the page supporting the value."},
                            "confidence": {"type": "number", "description": "0..1 how directly the quote states the value."},
                        },
                    },
                },
            },
        },
    )


class FactIn(pydantic.BaseModel):
    attribute: str
    value_text: str
    value_uz: str
    number_min: float | None = None
    number_max: float | None = None
    unit: str | None = None
    currency: str | None = None
    date: str | None = None
    items: list[str] | None = None
    boolean: bool | None = None
    quote: str
    confidence: float = 0.5


class SubmitIn(pydantic.BaseModel):
    source_url: str
    source_language: str
    facts: list[FactIn]


def value_signature(v: dict) -> str:
    """Key used for novelty within a run (rough; real agreement is decided in consensus)."""
    if v.get("number_min") is not None or v.get("number_max") is not None:
        return f"n:{v.get('number_min')}-{v.get('number_max')}:{(v.get('currency') or '').upper()}"
    if v.get("date"):
        return f"d:{v['date']}"
    if v.get("boolean") is not None:
        return f"b:{v['boolean']}"
    if v.get("items"):
        return "l:" + "|".join(sorted(evidence.normalize(i) for i in v["items"]))
    return "t:" + evidence.normalize(v.get("value_text", ""))[:200]


# --------------------------------------------------------------------------- research agent
SYSTEM = """You are a meticulous research agent for Opportunity Navigator, a platform that helps students \
from Uzbekistan study abroad. You fill a fixed list of attributes about ONE entity using the live web.

Rules:
- Use web_search to find pages and fetch_page to read them (read further chunks with next_offset when needed). Search in the entity's local language(s) AND in English; prefer official \
sources (government, immigration, embassy, university, scholarship provider) over blogs and aggregators.
- After reading each page, call submit_facts for that page (facts=[] if it had nothing). One call per page.
- Every fact needs the page URL and a VERBATIM quote copied exactly from the fetch_page text of that page, in its original language. \
Do not translate, paraphrase or stitch the quote. If you must skip text, use "..." between exact fragments.
- value_uz is the value in Uzbek (Latin script). value_text is the same value in concise English. Fill \
number/currency/unit/date/items/boolean fields whenever the value type allows; otherwise null.
- Never guess or infer a value no source states. If you cannot find an attribute, leave it out; it will be \
recorded as "not found".
- Critical attributes (money, visa, work rights) need at least 3 independent sources (different websites); \
keep looking for corroboration on those.
- Keep going while sources keep adding new facts or corroboration. The tool result tells you which \
attributes still need values or sources. Stop only when new sources stop adding anything.
"""


def _attribute_block(schema: AttributeSchema, keys: list[str]) -> str:
    lines = []
    for k in keys:
        a = schema.attr(k)
        if not a:
            continue
        extra = f" options={a['options']}" if a.get("options") else ""
        crit = f" CRITICAL (≥{a['min_sources']} independent sources)" if a.get("critical") else ""
        lines.append(f"- {k} [{a['value_type']}{extra}]{crit}: {a['description']}")
    return "\n".join(lines)


class ResearchSession:
    """State + submit_facts handler for one AgentRun."""

    def __init__(self, run: AgentRun, schema: AttributeSchema, keys: list[str]):
        self.run, self.schema, self.keys = run, schema, keys
        self.seen: dict[str, set] = {k: set() for k in keys}  # attribute -> value signatures verified
        self.domains: dict[str, set] = {k: set() for k in keys}  # attribute -> verified source domains
        self.no_new = 0

    def progress(self) -> dict:
        missing = [k for k in self.keys if not self.seen[k]]
        need_sources = {}
        for k in self.keys:
            a = self.schema.attr(k) or {}
            if self.seen[k] and len(self.domains[k]) < a.get("min_sources", 1):
                need_sources[k] = a.get("min_sources", 1) - len(self.domains[k])
        return {"attributes_without_verified_value": missing, "critical_needing_more_sources": need_sources}

    def handle(self, name: str, raw: dict):
        if name != "submit_facts":
            return f"Unknown tool {name}", True, False
        try:
            data = SubmitIn.model_validate(raw)
        except pydantic.ValidationError as e:
            return f"INVALID_INPUT: {e.errors()[:3]}", True, False

        report, new = [], False
        domain = evidence.domain_of(data.source_url)
        for f in data.facts:
            if f.attribute not in self.keys:
                report.append({"attribute": f.attribute, "accepted": False, "reason": "attribute not requested"})
                continue
            verdict = evidence.check(data.source_url, f.quote)
            value = f.model_dump(exclude={"attribute", "value_uz", "quote", "confidence"})
            Candidate.objects.create(
                run=self.run, attribute=f.attribute, value=value, value_uz=f.value_uz, source_url=data.source_url,
                domain=domain, quote=f.quote, language=data.source_language[:8], confidence=max(0, min(1, f.confidence)),
                verified=verdict.ok, reject_reason=verdict.reason, section=verdict.section[:500],
                page_hash=verdict.page_hash, section_hash=verdict.section_hash,
            )
            if verdict.ok:
                sig = value_signature(value)
                if sig not in self.seen[f.attribute] or domain not in self.domains[f.attribute]:
                    new = True
                self.seen[f.attribute].add(sig)
                self.domains[f.attribute].add(domain)
            report.append({"attribute": f.attribute, "accepted": verdict.ok, "reason": verdict.reason or "quote verified"})

        self.no_new = 0 if new else self.no_new + 1
        self.run.sources_submitted += 1
        self.run.consecutive_no_new = self.no_new
        self.run.save(update_fields=["sources_submitted", "consecutive_no_new"])
        saturated = self.no_new >= settings.SATURATION_SOURCES
        body = {
            "results": report,
            "new_information": new,
            "consecutive_sources_without_new_facts": self.no_new,
            "saturation_threshold": settings.SATURATION_SOURCES,
            **self.progress(),
        }
        return json.dumps(body, ensure_ascii=False), False, saturated

    def nudge(self):
        if self.no_new >= settings.SATURATION_SOURCES:
            return None
        p = self.progress()
        if not p["attributes_without_verified_value"] and not p["critical_needing_more_sources"]:
            return None
        return ("Saturation is not reached yet (only "
                f"{self.no_new}/{settings.SATURATION_SOURCES} consecutive sources without new facts). "
                f"Still open: {json.dumps(p, ensure_ascii=False)}. Try other queries, other languages, official "
                "sources; submit every page you read. If you have truly exhausted the web, keep submitting the "
                "pages you check so saturation can be measured.")


def build_user_prompt(entity, keys, schema) -> str:
    langs = [LANG_NAMES.get(code, code) for code in entity.local_languages()]
    langs_line = ", ".join(dict.fromkeys(langs + ["English"]))
    return (
        f"Entity: {entity.name}" + (f" ({entity.name_uz})" if entity.name_uz else "") + "\n"
        f"Type and location: {entity.context_line()}\n"
        + (f"Website: {entity.website}\n" if entity.website else "")
        + f"Search languages: {langs_line}\n"
        "Audience: citizens of Uzbekistan applying as international students.\n"
        "Parent-level facts (e.g. country visa rules) are researched separately; research only these attributes:\n"
        f"{_attribute_block(schema, keys)}"
    )


def run_research_agent(run: AgentRun) -> AgentRun:
    job = run.job
    entity = job.entity
    schema = AttributeSchema.objects.get(entity_type=job.content_type.model, version=job.schema_version)
    keys = [k for k in job.attributes if schema.attr(k)]
    session = ResearchSession(run, schema, keys)

    run.status, run.started_at, run.model = JobStatus.RUNNING, timezone.now(), settings.RESEARCH_MODEL
    run.save(update_fields=["status", "started_at", "model"])

    def on_turn(r: LoopResult):
        AgentRun.objects.filter(pk=run.pk).update(turns=r.turns, input_tokens=r.input_tokens,
                                                  output_tokens=r.output_tokens, cost_usd=r.cost_usd)

    try:
        res = run_tool_loop(SYSTEM, build_user_prompt(entity, keys, schema), [submit_facts_tool(keys)],
                            session.handle, nudge_text=session.nudge, on_turn=on_turn)
        run.stop_reason = res.stop_reason
        run.turns, run.input_tokens, run.output_tokens = res.turns, res.input_tokens, res.output_tokens
        run.cost_usd = res.cost_usd
        run.status = JobStatus.DONE
    except Exception as e:
        log.exception("agent run %s failed", run.pk)
        run.status, run.error = JobStatus.FAILED, f"{type(e).__name__}: {e}"[:2000]
    run.finished_at = timezone.now()
    run.save()
    return run
