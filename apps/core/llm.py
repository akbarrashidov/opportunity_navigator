"""LLM access (OpenAI-compatible Chat Completions) with a hard spend cap on OpenRouter.

Two providers:
- CHATBOT_LLM_* (e.g. GLM on api-llm.gpu.uz): every call that needs no OpenRouter server tool.
- OpenRouter: research agents (they use the `openrouter:web_search` server tool), or everything if
  CHATBOT_LLM_URL is unset.

Every response carries `usage.cost` (USD, including server-tool cost such as web search); we record
it in LLMSpend and refuse new calls once the cap is reached or the OpenRouter balance runs low.
"""
import json
import logging
import time
from decimal import Decimal

import httpx
from django.conf import settings
from django.db.models import Sum

log = logging.getLogger(__name__)
BASE = "https://openrouter.ai/api/v1"
_balance_cache = {"t": 0.0, "remaining": None}


class LLMError(Exception):
    pass


class BudgetExceeded(LLMError):
    pass


def _headers():
    if not settings.OPENROUTER_API_KEY:
        raise LLMError("OpenRouter key is not set (KEY in .env)")
    return {"Authorization": f"Bearer {settings.OPENROUTER_API_KEY}", "X-Title": "Opportunity Navigator"}


def spent_usd() -> Decimal:
    from .models import LLMSpend

    return LLMSpend.objects.aggregate(s=Sum("cost_usd"))["s"] or Decimal("0")


def remaining_credit() -> float | None:
    """Remaining OpenRouter credit (key limit, else account balance); cached for 60 s."""
    if not settings.OPENROUTER_API_KEY:
        return None
    if time.time() - _balance_cache["t"] < 60:
        return _balance_cache["remaining"]
    remaining = None
    try:
        with httpx.Client(timeout=15, headers=_headers()) as c:
            key = c.get(f"{BASE}/key").json().get("data", {})
            remaining = key.get("limit_remaining")
            if remaining is None:
                cr = c.get(f"{BASE}/credits").json().get("data", {})
                if "total_credits" in cr:
                    remaining = float(cr["total_credits"]) - float(cr.get("total_usage", 0))
    except (httpx.HTTPError, ValueError) as e:
        log.warning("could not read OpenRouter balance: %s", e)
    _balance_cache.update(t=time.time(), remaining=remaining)
    return remaining


def ensure_budget():
    spent = spent_usd()
    if spent >= Decimal(str(settings.LLM_BUDGET_USD)):
        raise BudgetExceeded(f"LLM budget reached: ${spent:.3f} of ${settings.LLM_BUDGET_USD}")
    rem = remaining_credit()
    if rem is not None and rem < settings.LLM_MIN_BALANCE_USD:
        raise BudgetExceeded(f"OpenRouter balance too low: ${rem:.3f}")


def _use_chatbot(tools) -> bool:
    if not (settings.CHATBOT_LLM_URL and settings.CHATBOT_LLM_KEY and settings.CHATBOT_LLM_MODEL):
        return False
    return not any(str(t.get("type", "")).startswith("openrouter:") for t in tools or [])


def _chatbot_chat(messages, *, tools, response_format, max_tokens, purpose, extra=None) -> dict:
    from .models import LLMSpend

    body = {"model": settings.CHATBOT_LLM_MODEL, "messages": messages, "max_tokens": max_tokens, **(extra or {})}
    if tools:
        body["tools"] = tools
    if response_format:
        body["response_format"] = response_format
    headers = {"Authorization": f"Bearer {settings.CHATBOT_LLM_KEY}"}
    last_err = None
    for attempt in range(4):
        try:
            with httpx.Client(timeout=180, headers=headers) as c:
                r = c.post(f"{settings.CHATBOT_LLM_URL}/chat/completions", json=body)
            if r.status_code in (408, 429) or r.status_code >= 500:
                last_err = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(min(30, 2 ** attempt * 2))
                continue
            if r.status_code >= 400:
                raise LLMError(f"HTTP {r.status_code}: {r.text[:500]}")
            data = r.json()
            if "error" in data and not data.get("choices"):
                raise LLMError(str(data["error"])[:500])
            u = data.get("usage") or {}
            LLMSpend.objects.create(purpose=purpose, model=data.get("model", body["model"]),
                                    prompt_tokens=u.get("prompt_tokens") or 0,
                                    completion_tokens=u.get("completion_tokens") or 0, cost_usd=Decimal("0"))
            return data
        except httpx.HTTPError as e:
            last_err = f"{type(e).__name__}: {e}"
            time.sleep(min(30, 2 ** attempt * 2))
    raise LLMError(f"chatbot LLM request failed after retries: {last_err}")


def chat(messages, *, model=None, tools=None, response_format=None, reasoning_effort=None,
         max_tokens=8000, purpose="other", session_id=None, max_tool_calls=None, extra=None) -> dict:
    """One Chat Completions request. Returns the raw JSON (choices[0].message etc.).
    `extra`: provider-specific body fields (tool_choice, temperature) — chatbot provider only."""
    from .models import LLMSpend

    if _use_chatbot(tools):
        return _chatbot_chat(messages, tools=tools, response_format=response_format, max_tokens=max_tokens,
                             purpose=purpose, extra=extra)
    ensure_budget()
    body = {"model": model or settings.ASSIST_MODEL, "messages": messages, "max_tokens": max_tokens,
            "cache_control": {"type": "ephemeral"}}  # Anthropic automatic prompt caching
    if tools:
        body["tools"] = tools
    if response_format:
        body["response_format"] = response_format
    if reasoning_effort:
        body["reasoning"] = {"effort": reasoning_effort}
    if session_id:
        body["session_id"] = session_id
    if max_tool_calls is not None:
        body["max_tool_calls"] = max_tool_calls  # server-side tool steps (web searches) inside this one request  # sticky routing → cache hits across turns
    last_err = None
    for attempt in range(5):
        try:
            with httpx.Client(timeout=300, headers=_headers()) as c:
                r = c.post(f"{BASE}/chat/completions", json=body)
            if r.status_code == 402:
                raise BudgetExceeded("OpenRouter: insufficient credits (402)")
            if r.status_code in (408, 429) or r.status_code >= 500:
                last_err = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(min(60, 2 ** attempt * 3))
                continue
            if r.status_code >= 400:
                raise LLMError(f"HTTP {r.status_code}: {r.text[:500]}")
            data = r.json()
            if "error" in data and not data.get("choices"):
                raise LLMError(str(data["error"])[:500])
            u = data.get("usage") or {}
            LLMSpend.objects.create(
                purpose=purpose, model=data.get("model", body["model"]),
                prompt_tokens=u.get("prompt_tokens") or 0, completion_tokens=u.get("completion_tokens") or 0,
                cached_tokens=(u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
                cost_usd=Decimal(str(u.get("cost") or 0)),
            )
            return data
        except httpx.HTTPError as e:
            last_err = f"{type(e).__name__}: {e}"
            time.sleep(min(60, 2 ** attempt * 3))
    raise LLMError(f"OpenRouter request failed after retries: {last_err}")


def json_call(system: str, user: str, schema: dict, *, model=None, effort="low", max_tokens=8000, purpose="json",
              with_usage=False):
    """Structured-output call (no tools). The schema is enforced by the provider and re-parsed here."""
    data = chat(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        model=model, max_tokens=max_tokens, reasoning_effort=effort, purpose=purpose,
        response_format={"type": "json_schema", "json_schema": {"name": "result", "strict": True, "schema": schema}},
    )
    choice = data["choices"][0]
    if choice.get("finish_reason") == "length":
        raise LLMError("structured output truncated by max_tokens")
    text = choice["message"].get("content") or ""
    text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    out = json.loads(text)
    if with_usage:
        u = data.get("usage") or {}
        return out, (u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0)
    return out
