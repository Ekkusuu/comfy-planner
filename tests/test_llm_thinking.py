"""Thinking: where a model's levels come from (the provider's list, models.dev, the name), the request field of each level, and the
models.dev catalogue itself (public, no credentials, one allowlisted host, kept on disk for a day)."""
import json

import httpx
import pytest

from app.llm.net import GuardedHttp
from app.llm.providers import modelsdev, thinking
from tests.llm_fakes import Router

T = thinking.describe


def levels(*a, **kw):
    t = T(*a, **kw)
    return None if t is None else list(t.levels)


# ---------- which levels a model offers ----------

def test_the_models_dev_record_gives_the_levels_in_the_providers_words():
    gpt5 = {"reasoning": True, "options": [{"type": "effort", "values": ["none", "low", "medium", "high", "xhigh"]}]}
    assert levels("openai", "gpt-5.5", gpt5) == ["none", "low", "medium", "high", "xhigh"]
    assert levels("chatgpt", "gpt-5.5", gpt5) == ["low", "medium", "high", "xhigh"]                 # the ChatGPT backend has no none or minimal
    deepseek = {"reasoning": True, "options": [{"type": "toggle"}, {"type": "effort", "values": ["low", "high", "max"]}]}
    assert levels("deepseek", "deepseek-v4-pro", deepseek) == ["off", "low", "high", "max"]
    assert levels("opencode-go", "glm-5.2", {"reasoning": True, "options": [{"type": "effort", "values": ["high", "max"]}]}) == ["high", "max"]
    assert levels("gemini", "gemini-2.5-flash-lite", {"reasoning": True, "options": [{"type": "toggle"}, {"type": "budget_tokens", "min": 512}]}) == ["off", "low", "medium", "high"]


def test_a_model_that_cannot_reason_has_no_thinking_control():
    assert T("openai", "gpt-4o", {"reasoning": False, "options": []}) is None
    assert T("opencode-zen", "some-model", {"reasoning": False, "options": []}) is None
    assert T("openai", "gpt-4o") is None                                  # no catalogue: the name says it is not a reasoning model


def test_the_providers_own_list_wins_over_the_catalogue():
    entry = {"reasoning": True, "options": [{"type": "effort", "values": ["low", "high"]}]}
    assert T("openrouter", "x/y", entry, {"reasoning": False}) is None
    assert levels("openrouter", "x/y", None, {"reasoning": True}) == ["low", "medium", "high"]                 # it reasons and says no more
    assert levels("openrouter", "x/y", {"reasoning": True, "options": [{"type": "effort", "values": ["none", "medium", "high"]}]}, {"reasoning": True}) == ["none", "medium", "high"]
    assert T("gemini", "gemini-2.5-flash", entry, {"reasoning": False}) is None
    assert levels("gemini", "gemini-3-pro-preview", None, {"reasoning": True}) == ["low", "high"]
    assert levels("gemini", "gemini-2.5-flash", None, {"reasoning": True}) == ["off", "low", "medium", "high"]


def test_the_chatgpt_sign_in_list_gives_levels_and_a_default():
    t = T("chatgpt", "gpt-5.6-luna", None, {"levels": ["low", "medium", "high"], "default": "medium"})
    assert list(t.levels) == ["low", "medium", "high"] and t.default == "medium"
    assert T("chatgpt", "gpt-5.6-luna", None, {"levels": [], "default": ""}) is None                 # the list says it has no levels


def test_the_name_is_only_the_last_resort():
    assert levels("openai", "gpt-5.2") == ["none", "low", "medium", "high", "xhigh"]
    assert levels("openai", "gpt-5-mini") == ["minimal", "low", "medium", "high"]
    assert levels("openai", "o3-mini") == ["low", "medium", "high"]
    assert levels("chatgpt", "gpt-6.2-sol-fast") == ["low", "medium", "high"]
    assert levels("gemini-login", "gemini-3-flash-preview") == ["minimal", "low", "medium", "high"]
    assert levels("gemini-login", "gemini-2.5-pro") == ["low", "medium", "high"]               # a 2.5 Pro model can't switch thinking off
    assert T("gemini-login", "gemini-2.0-flash") is None
    assert levels("deepseek", "deepseek-chat") == ["off", "on"]
    assert T("opencode-go", "kimi-k2") is None


def test_a_custom_server_has_no_thinking_control():
    assert T("custom", "whatever", {"reasoning": True, "options": [{"type": "toggle"}]}, {"reasoning": True}) is None


# ---------- the request field of a level ----------

def test_levels_become_each_providers_own_fields():
    assert thinking.chat_params("openai", "none") == {"reasoning_effort": "none"}
    assert thinking.chat_params("openai", "") == {} and thinking.chat_params("openai", "nonsense") == {}
    assert thinking.chat_params("deepseek", "off") == {"thinking": {"type": "disabled"}}
    assert thinking.chat_params("deepseek", "on") == {"thinking": {"type": "enabled"}}
    assert thinking.chat_params("deepseek", "high") == {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    assert thinking.chat_params("openrouter", "off") == {"reasoning": {"enabled": False}}
    assert thinking.chat_params("openrouter", "low") == {"reasoning": {"effort": "low"}}
    assert thinking.chat_params("opencode-go", "high") == {"reasoning_effort": "high"}
    assert thinking.responses_effort("medium") == "medium" and thinking.responses_effort("") is None
    assert thinking.gemini_thinking("gemini-2.5-flash", "off") == {"thinkingBudget": 0}
    assert thinking.gemini_thinking("gemini-2.5-pro", "high") == {"thinkingBudget": 24576}
    assert thinking.gemini_thinking("gemini-3-pro-preview", "low") == {"thinkingLevel": "LOW"}
    assert thinking.gemini_thinking("gemini-3-flash-preview", "minimal") == {"thinkingLevel": "MINIMAL"}
    assert thinking.gemini_thinking("gemini-3-flash-preview", "") is None


# ---------- models.dev ----------

CATALOGUE = {
    "openai": {"models": {"gpt-5.5": {"reasoning": True, "reasoning_options": [{"type": "effort", "values": ["low", "high"]}], "cost": {"input": 1}, "name": "x"},
                          "gpt-4o": {"reasoning": False}}},
    "deepseek": {"models": {"deepseek-flash": {"reasoning": True, "reasoning_options": [{"type": "toggle"}]}}},
    "some-other-provider": {"models": {"x": {"reasoning": True}}},
}


def test_only_what_is_needed_is_kept_from_the_catalogue():
    slim = modelsdev.slim(CATALOGUE)
    assert set(slim) == {"openai", "deepseek"}
    assert slim["openai"]["gpt-5.5"] == {"reasoning": True, "options": [{"type": "effort", "values": ["low", "high"]}]} and slim["openai"]["gpt-4o"]["reasoning"] is False
    assert modelsdev.find(slim, "chatgpt", "gpt-5.5") == slim["openai"]["gpt-5.5"] and modelsdev.find(slim, "custom", "x") is None and modelsdev.find(None, "openai", "x") is None


@pytest.fixture
def md(tmp_path):
    router = Router().add("GET", "https://models.dev/api.json", CATALOGUE)
    now = [1000.0]
    http = GuardedHttp(router.transport())
    yield modelsdev.ModelsDev(http, tmp_path / "cache" / "models-dev.json", lambda: now[0]), router, now, tmp_path
    # (the client is closed with the loop)


async def test_the_catalogue_is_a_plain_get_with_no_credentials_and_is_kept_a_day(md):
    catalogue, router, now, tmp_path = md
    first = await catalogue.catalogue()
    assert first["openai"]["gpt-5.5"]["reasoning"] and len(router.calls) == 1
    sent = router.calls[0]
    assert sent.method == "GET" and str(sent.url) == "https://models.dev/api.json" and not sent.content
    assert not {"authorization", "x-api-key", "x-goog-api-key", "cookie", "proxy-authorization"} & set(sent.headers) and not sent.url.query
    assert modelsdev.HOSTS == frozenset({"models.dev"})
    now[0] += 3600
    assert await catalogue.catalogue() is first and len(router.calls) == 1                   # young enough: not asked again
    assert json.loads((tmp_path / "cache" / "models-dev.json").read_text(encoding="utf-8"))["models"]["openai"]["gpt-5.5"]["reasoning"] is True
    now[0] += 25 * 3600
    await catalogue.catalogue()
    assert len(router.calls) == 2


async def test_a_fresh_start_uses_the_copy_on_disk(md):
    catalogue, router, now, tmp_path = md
    await catalogue.catalogue()
    again = modelsdev.ModelsDev(GuardedHttp(Router().transport()), tmp_path / "cache" / "models-dev.json", lambda: now[0] + 60)
    assert (await again.catalogue())["openai"]["gpt-4o"]["reasoning"] is False             # no request was needed (and none could be answered)


async def test_when_it_cannot_be_fetched_the_old_copy_is_used_and_without_one_the_names_are_the_guide(md):
    catalogue, router, now, tmp_path = md
    await catalogue.catalogue()
    router.routes.clear()
    router.add("GET", "https://models.dev/", httpx.Response(503, text="down"))
    now[0] += 25 * 3600
    assert (await catalogue.catalogue())["openai"]                                          # stale, but better than nothing
    nothing = modelsdev.ModelsDev(GuardedHttp(router.transport()), tmp_path / "other" / "models-dev.json", lambda: now[0])
    assert await nothing.catalogue() is None
    assert levels("openai", "gpt-5.2", modelsdev.find(None, "openai", "gpt-5.2")) == ["none", "low", "medium", "high", "xhigh"]


async def test_a_redirect_to_another_host_is_refused(md):
    catalogue, router, now, tmp_path = md
    router.routes.clear()
    router.add("GET", "https://models.dev/", httpx.Response(302, headers={"location": "https://evil.example/api.json"}))
    router.add("GET", "https://evil.example/", CATALOGUE)
    fresh = modelsdev.ModelsDev(GuardedHttp(router.transport()), tmp_path / "x" / "models-dev.json", lambda: now[0])
    assert await fresh.catalogue() is None and not router.sent("https://evil.example")


async def test_garbage_from_the_catalogue_is_not_kept(md):
    catalogue, router, now, tmp_path = md
    router.routes.clear()
    router.add("GET", "https://models.dev/", httpx.Response(200, text="<html>not json</html>"))
    assert await catalogue.catalogue() is None and not (tmp_path / "cache" / "models-dev.json").exists()
