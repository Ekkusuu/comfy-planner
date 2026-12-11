"""Providers are asked not to keep requests, and the log keeps call details only unless asked for the text.

Covers the "no provider history" change: OpenAI `store: false` (dropped and retried when refused),
OpenRouter `data_collection: deny` (a model without a private endpoint is a model error), Gemini `store: false`
on the API-key path only, token counts on every reply, the call-details-only llm-calls.log by default, the
`llm_log_text` setting (TOML, Settings page, refused over MCP).
"""
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app import llm as llm_pkg
from app.config import CONFIG_PATH, load_config
from app.llm.client import LlmClient
from app.llm.auth.oauth import Credentials
from app.llm.connections import Connection
from app.llm.errors import LlmError
from app.llm.providers.base import ChatRequest, token_counts
from app.llm.runtime import LlmRuntime
from app.logs import LLM_LOG, close_logging, setup_logging
from app.main import create_app
from app.mcp_server import PROGRAM_SETTINGS
from tests.llm_fakes import Router, body, chat_answer, fake_store, sse
from tests.test_mcp_server import call_err, make_server

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["a"], "properties": {"a": {"type": "string", "maxLength": 5}}}
KEY = "key-" + "Z9x8C7v6B5n4"            # made up
WAYS = {"openai": ("openai", "key"), "gemini": ("google", "key"), "gemini-login": ("google", "login"),
        "opencode-go": ("opencode-go", "key"), "deepseek": ("deepseek", "key"),
        "openrouter": ("openrouter", "key"), "custom": ("custom", "key")}


class Reply(BaseModel):
    name: str
    family: str


def mk(provider: str, **extra) -> Connection:
    vendor, method = WAYS[provider]
    return Connection(vendor, extra.pop("method", method), **extra)


def req(model="m1", level="", **kw):
    return ChatRequest("demo", [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}], SCHEMA, model, level, **kw)


@pytest.fixture
async def rt(tmp_path, config):
    router = Router()
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
    runtime = LlmRuntime(config, router.transport(), fake_store(tmp_path), sleep=sleep)
    runtime.router, runtime.slept = router, slept
    yield runtime
    await runtime.close()


def with_key(rt, conn, key=KEY):
    rt.store.save(conn.secret_name, {"api_key": key})


def sign_in(rt, provider, **kw):
    rt.store.save(f"login-{provider}", Credentials("ACCESS-1-abcdefgh", "REFRESH-1-abcdefgh", 9e12, **kw).to_dict())


@pytest.fixture
def task(tmp_path, monkeypatch):
    """A tiny task 'demo' with its own prompt and schema files."""
    (tmp_path / "prompts").mkdir()
    (tmp_path / "schemas").mkdir()
    (tmp_path / "prompts" / "demo.md").write_text("You are a test.\n---\nFacts: {{facts}}\nText: {{text}}", encoding="utf-8")
    (tmp_path / "schemas" / "demo.json").write_text(json.dumps({
        "type": "object", "required": ["name", "family", "tags"],
        "properties": {"name": {"type": "string"}, "family": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}}}}), encoding="utf-8")
    monkeypatch.setattr(llm_pkg.client, "PROMPTS_DIR", tmp_path / "prompts")
    monkeypatch.setattr(llm_pkg.client, "SCHEMAS_DIR", tmp_path / "schemas")
    monkeypatch.setitem(llm_pkg.client.TASK_MODELS, "demo", Reply)


def fake_server(*contents, finish="stop"):
    """A transport that answers /v1/chat/completions with the given message contents, one per request."""
    requests, queue = [], list(contents)

    def handler(request: httpx.Request):
        requests.append(json.loads(request.content))
        text = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(text, int):
            return httpx.Response(text, text="server error")
        return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": finish}]})
    return httpx.MockTransport(handler), requests


# ---------- OpenAI: store: false ----------

async def test_openai_asks_the_provider_not_to_keep_the_request(rt):
    p = mk("openai")
    with_key(rt, p)
    rt.router.add("POST", "https://api.openai.com/v1/chat/completions", chat_answer('{"a": "x"}'))
    await rt.backend(p, "gpt-5-mini").complete(req("gpt-5-mini", "medium"))
    assert body(rt.router.calls[0])["store"] is False


@pytest.mark.parametrize("status", [400, 422])
async def test_openai_retries_without_store_when_the_provider_refuses_it(rt, status):
    p = mk("openai")
    with_key(rt, p)

    def answer(request):
        if "store" in body(request):
            return httpx.Response(status, json={"error": {"message": "Unrecognized request argument supplied: store"}})
        return chat_answer('{"a": "ok"}')
    rt.router.add("POST", "https://api.openai.com/", answer)
    assert (await rt.backend(p, "m1").complete(req())).text == '{"a": "ok"}'
    first, second = (body(c) for c in rt.router.calls)
    assert first["store"] is False and "store" not in second
    assert second["response_format"] == {"type": "json_schema",           # the refusal was about store, not the schema
                                        "json_schema": {"name": "demo", "strict": True, "schema": first["response_format"]["json_schema"]["schema"]}}


async def test_openai_remembers_a_refused_store_field(rt):
    p = mk("openai")
    with_key(rt, p)

    def answer(request):
        if "store" in body(request):
            return httpx.Response(400, json={"error": {"message": "Unknown field store"}})
        return chat_answer("{}")
    rt.router.add("POST", "https://api.openai.com/", answer)
    await rt.backend(p, "m1").complete(req())
    await rt.backend(p, "m1").complete(req())
    assert "store" not in body(rt.router.calls[-1]) and len(rt.router.calls) == 3


@pytest.mark.parametrize("vendor,prefix,extra", [
    ("deepseek", "https://api.deepseek.com", {}),
    ("opencode-go", "https://opencode.ai", {}),
    ("openrouter", "https://openrouter.ai", {}),
    ("custom", "http://127.0.0.1:1234", {"base_url": "http://127.0.0.1:1234/v1"})])
async def test_other_providers_send_no_store_field(rt, vendor, prefix, extra):
    p = mk(vendor, **extra)
    with_key(rt, p)
    rt.router.add("POST", prefix, chat_answer("{}"))
    await rt.backend(p, "m").complete(req("m"))
    assert "store" not in body(rt.router.calls[0])


# ---------- OpenRouter: data_collection deny ----------

async def test_openrouter_uses_only_endpoints_that_keep_no_data(rt):
    p = mk("openrouter")
    with_key(rt, p)
    rt.router.add("POST", "https://openrouter.ai/api/v1/chat/completions", chat_answer("{}"))
    await rt.backend(p, "x/y").complete(req("x/y", "low"))
    assert body(rt.router.calls[0])["provider"] == {"data_collection": "deny"}


async def test_openrouter_keeps_the_no_data_request_when_stepping_down(rt):
    p = mk("openrouter")
    with_key(rt, p)
    seen = []

    def answer(request):
        seen.append(body(request))
        if seen[-1].get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, json={"error": {"message": "response_format json_schema is not supported by this model"}})
        return chat_answer('{"a": "ok"}')
    rt.router.add("POST", "https://openrouter.ai/", answer)
    assert (await rt.backend(p, "m1").complete(req())).text == '{"a": "ok"}'
    assert [b["provider"] for b in seen] == [{"data_collection": "deny"}] * 2
    assert seen[1]["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize("status,text", [
    (404, '{"error": {"message": "No endpoints found matching your data policy"}}'),
    (503, '{"error": {"message": "No available model provider that meets your routing requirements"}}')])
async def test_openrouter_without_a_private_endpoint_is_a_model_error(rt, status, text):
    p = mk("openrouter")
    with_key(rt, p)
    rt.router.add("POST", "https://openrouter.ai/", httpx.Response(status, text=text))
    with pytest.raises(LlmError) as e:
        await rt.backend(p, "x/y").complete(req("x/y"))
    assert e.value.kind == "model" and "keeps no data" in e.value.message


async def test_openrouter_ordinary_404_is_not_a_no_data_error(rt):
    p = mk("openrouter")
    with_key(rt, p)
    rt.router.add("POST", "https://openrouter.ai/", httpx.Response(404, json={"error": {"message": "The model `nope` does not exist"}}))
    with pytest.raises(LlmError) as e:
        await rt.backend(p, "nope").complete(req("nope"))
    assert e.value.kind == "model" and "keeps no data" not in e.value.message


# ---------- Gemini: store only with an API key ----------

async def test_gemini_api_key_asks_not_to_log_the_request(rt):
    p = mk("gemini")
    with_key(rt, p)
    rt.router.add("POST", "https://generativelanguage.googleapis.com/", {"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}]})
    await rt.backend(p, "gemini-2.5-flash").complete(req("gemini-2.5-flash"))
    call = body(rt.router.calls[0])
    assert call["store"] is False and call["generationConfig"]["responseMimeType"] == "application/json"


async def test_gemini_sign_in_sends_no_store_field(rt):
    p = mk("gemini-login")
    sign_in(rt, "gemini-login", project_id="proj-123")
    rt.router.add("POST", "https://cloudcode-pa.googleapis.com/v1internal:generateContent",
                  {"response": {"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}]}})
    await rt.backend(p, "gemini-2.5-pro").complete(req("gemini-2.5-pro"))
    wrapped = body(rt.router.calls[0])
    assert "store" not in wrapped and "store" not in wrapped["request"]


# ---------- token counts on every reply ----------

async def test_chat_completions_replies_carry_token_counts(rt):
    p = mk("openai")
    with_key(rt, p)
    rt.router.add("POST", "https://api.openai.com/", {"choices": [{"message": {"content": '{"a": "x"}'}, "finish_reason": "stop"}],
                                                     "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16}})
    assert (await rt.backend(p, "m").complete(req("m"))).tokens == {"in": 12, "out": 4}


async def test_chat_completions_without_usage_carries_no_tokens(rt):
    p = mk("openai")
    with_key(rt, p)
    rt.router.add("POST", "https://api.openai.com/", chat_answer("{}"))
    assert (await rt.backend(p, "m").complete(req("m"))).tokens == {}


def test_token_counts_ignores_missing_or_non_integer_values():
    assert token_counts(None, "prompt_tokens", "completion_tokens") == {}
    assert token_counts({"prompt_tokens": "12", "completion_tokens": None}, "prompt_tokens", "completion_tokens") == {}
    assert token_counts({"prompt_tokens": 3}, "prompt_tokens", "completion_tokens") == {"in": 3}


async def test_gemini_replies_carry_token_counts(rt):
    p = mk("gemini")
    with_key(rt, p)
    rt.router.add("POST", "https://generativelanguage.googleapis.com/",
                  {"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}],
                   "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 3, "totalTokenCount": 10}})
    assert (await rt.backend(p, "gemini-2.5-flash").complete(req("gemini-2.5-flash"))).tokens == {"in": 7, "out": 3}


async def test_responses_replies_carry_token_counts(rt):
    p = Connection("openai", "login")
    sign_in(rt, "chatgpt")
    rt.router.add("POST", "https://api.openai.com/v1/responses", sse(
        {"type": "response.output_text.delta", "delta": "{}"},
        {"type": "response.completed", "response": {"status": "completed", "usage": {"input_tokens": 9, "output_tokens": 2}}}))
    assert (await rt.backend(p, "m").complete(req("m"))).tokens == {"in": 9, "out": 2}


async def test_local_replies_carry_token_counts(config):
    def handler(request: httpx.Request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 11, "completion_tokens": 3}})
    reply = await LlmClient(config, httpx.MockTransport(handler))._chat("demo", [{"role": "user", "content": "hi"}], SCHEMA)
    assert reply.tokens == {"in": 11, "out": 3}


# ---------- the log keeps call details only, by default ----------

def logged(tmp_path):
    return (tmp_path / "logs" / LLM_LOG).read_text(encoding="utf-8")


async def test_accepted_calls_log_only_details_by_default(config, task, tmp_path):
    assert config.llm_log_text is False
    setup_logging(tmp_path / "logs")
    try:
        transport, _ = fake_server('{"name": "REQ-REPLY-Alpha", "family": "Anima"}')
        await LlmClient(config, transport).call("demo", {"facts": "f", "text": "REQ-TEXT-Alpha SENTENCE"})
    finally:
        close_logging()
    text = logged(tmp_path)
    assert text.count("===== ") == 1 and "result: accepted" in text
    assert "----- request" not in text and "----- reply" not in text
    assert "REQ-TEXT-Alpha SENTENCE" not in text and "REQ-REPLY-Alpha" not in text


async def test_rejected_calls_log_only_details_by_default(config, task, tmp_path):
    setup_logging(tmp_path / "logs")
    try:
        transport, _ = fake_server("REJ-REPLY-Beta not json at all")
        result = await LlmClient(config, transport).call("demo", {"facts": "f", "text": "REJ-TEXT-Beta SENTENCE"})
    finally:
        close_logging()
    assert result["needs_attention"]
    text = logged(tmp_path)
    assert text.count("===== ") == 2 and "result: rejected (not valid JSON)" in text
    assert "----- request" not in text and "REJ-TEXT-Beta SENTENCE" not in text and "REJ-REPLY-Beta" not in text


async def test_cut_off_calls_log_only_details_by_default(config, task, tmp_path):
    setup_logging(tmp_path / "logs")
    try:
        transport, _ = fake_server('{"name": "CUT-REPLY-Gamma", "famil', finish="length")
        result = await LlmClient(config, transport).call("demo", {"facts": "f", "text": "CUT-TEXT-Gamma SENTENCE"})
    finally:
        close_logging()
    assert result["needs_attention"] and "cut off" in result["error"]
    text = logged(tmp_path)
    assert "result: rejected (cut off)" in text and "----- reply" not in text
    assert "CUT-TEXT-Gamma SENTENCE" not in text and "CUT-REPLY-Gamma" not in text


async def test_failed_server_errors_log_only_details_by_default(config, task, tmp_path):
    setup_logging(tmp_path / "logs")
    try:
        transport = httpx.MockTransport(lambda r: httpx.Response(500, text="PROVIDER-SAYS-BROKEN-Delta"))
        result = await LlmClient(config, transport).call("demo", {"facts": "f", "text": "FAIL-TEXT-Delta SENTENCE"})
    finally:
        close_logging()
    assert result["needs_attention"] and "500" in result["error"]
    text = logged(tmp_path)
    assert "result: failed (HTTP 500)" in text and "----- result: failed:" not in text
    assert "PROVIDER-SAYS-BROKEN-Delta" not in text and "FAIL-TEXT-Delta SENTENCE" not in text


async def test_failed_network_errors_log_only_details_by_default(config, task, tmp_path):
    setup_logging(tmp_path / "logs")
    try:
        def down(request):
            raise httpx.ConnectError("offline")
        result = await LlmClient(config, httpx.MockTransport(down)).call("demo", {"facts": "f", "text": "NET-TEXT-Epsilon SENTENCE"})
    finally:
        close_logging()
    assert result["needs_attention"]
    text = logged(tmp_path)
    assert "result: failed (ConnectError)" in text and "didn't answer" not in text
    assert "NET-TEXT-Epsilon SENTENCE" not in text


async def test_failed_provider_errors_log_only_details_by_default(config, task, tmp_path):
    router = Router()
    runtime = LlmRuntime(config, router.transport(), fake_store(tmp_path))
    runtime.store.save("key-opencode-go", {"api_key": KEY})
    config.llm_connections = [Connection("opencode-go", "key")]
    config.llm_active, config.llm_active_model = "opencode-go", "kimi-k2"
    client = LlmClient(config, httpx.MockTransport(lambda r: httpx.Response(500, text="unused")), runtime)
    setup_logging(tmp_path / "logs")
    try:
        router.add("POST", "https://opencode.ai/", httpx.Response(401, text="no"))
        result = await client.call("demo", {"facts": "f", "text": "PROV-TEXT-Zeta SENTENCE"})
    finally:
        close_logging()
        await client.close()
        await runtime.close()
    assert result["needs_attention"] and "API key" in result["error"]
    text = logged(tmp_path)
    assert "result: failed (login)" in text and "It said" not in text
    assert "PROV-TEXT-Zeta SENTENCE" not in text


# ---------- with the setting on: the full redacted call ----------

async def test_full_text_logging_keeps_the_request_reply_and_token_counts(config, task, tmp_path):
    setup_logging(tmp_path / "logs")
    config.llm_log_text = True
    try:
        def handler(request: httpx.Request):
            return httpx.Response(200, json={"choices": [{"message": {"content": '{"name": "FULL-REPLY-Eta", "family": "Anima"}'},
                                                          "finish_reason": "stop"}],
                                             "usage": {"prompt_tokens": 11, "completion_tokens": 3}})
        await LlmClient(config, httpx.MockTransport(handler)).call("demo", {"facts": "f", "text": "FULL-TEXT-Eta SENTENCE"})
    finally:
        close_logging()
    text = logged(tmp_path)
    assert "tokens in 11 out 3" in text
    assert "----- request" in text and "FULL-TEXT-Eta SENTENCE" in text
    assert "FULL-REPLY-Eta" in text and "----- result: accepted" in text


async def test_full_text_logging_keeps_a_failed_error_but_hides_secrets(config, task, tmp_path):
    setup_logging(tmp_path / "logs")
    config.llm_log_text = True
    try:
        transport = httpx.MockTransport(lambda r: httpx.Response(500, text="PROVIDER-SAYS-BROKEN-Theta"))
        result = await LlmClient(config, transport).call("demo", {"facts": "f",
            "text": "my key is Authorization: Bearer SECRET-TOKEN-Thetaabc and FAIL-TEXT-Theta SENTENCE"})
    finally:
        close_logging()
    assert result["needs_attention"]
    text = logged(tmp_path)
    assert "PROVIDER-SAYS-BROKEN-Theta" in text and "FAIL-TEXT-Theta SENTENCE" in text
    assert "SECRET-TOKEN-Thetaabc" not in text and "***" in text


# ---------- the llm_log_text setting ----------

def test_log_text_is_off_by_default(config, tmp_path):
    assert config.llm_log_text is False
    missing = tmp_path / "config" / "app.toml"
    from app.config import load_config as load
    assert load(missing).llm_log_text is False


@pytest.mark.parametrize("line,expected", [
    ("log_text = true", True),
    ("log_text = false", False),
    ('log_text = "true"', False),
    ("log_text = 1", False),
    ("", False)])
def test_only_a_real_true_turns_log_text_on(tmp_path, line, expected):
    path = tmp_path / "app.toml"
    path.write_text(f"[llm]\n{line}\n" if line else "[llm]\n", encoding="utf-8")
    assert load_config(path).llm_log_text is expected


EXAMPLE_PATH = CONFIG_PATH.with_name("app.example.toml")      # the tracked template: tests never need the owner's own app.toml


@pytest.fixture
def toml_path(tmp_path):
    """A copy of the example settings file (CRLF, comments and all), with an install folder that exists."""
    path = tmp_path / "app.toml"
    (tmp_path / "comfy").mkdir()
    text = EXAMPLE_PATH.read_bytes().decode("utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
    start = text.index("install_dir = ")
    end = text.index("\r\n", start)
    path.write_bytes((text[:start] + f"install_dir = '{tmp_path / 'comfy'}'" + text[end:]).encode("utf-8"))
    return path


@pytest.fixture
def client(toml_path, comfy, tmp_path):
    config = load_config(toml_path)
    config.data_dir = tmp_path / "data"
    with TestClient(create_app(config, comfy=comfy, start_worker=False, config_path=toml_path)) as c:
        yield c


def test_settings_page_saves_log_text_and_applies_at_once(client, toml_path):
    assert client.get("/api/config").json()["llm_log_text"] is False
    res = client.put("/api/config", json={"llm_log_text": True})
    assert res.status_code == 200 and res.json()["changed"] == ["llm_log_text"]
    assert client.app.state.config.llm_log_text is True                     # in use without a restart
    assert client.get("/api/config").json()["llm_log_text"] is True
    assert "log_text = true" in toml_path.read_text(encoding="utf-8")
    assert load_config(toml_path).llm_log_text is True


def test_settings_page_rejects_a_non_boolean_log_text(client, toml_path):
    before = toml_path.read_bytes()
    res = client.put("/api/config", json={"llm_log_text": "yes"})
    assert res.status_code == 422 and "llm_log_text" in res.json()["errors"]
    assert toml_path.read_bytes() == before and client.app.state.config.llm_log_text is False


async def test_mcp_update_settings_refuses_log_text(config, comfy, tmp_path):
    assert "llm_log_text" in PROGRAM_SETTINGS
    toml = tmp_path / "app.toml"
    toml.write_text("[llm]\nkeep_loaded_seconds = 0\n", encoding="utf-8")
    before = toml.read_bytes()
    with TestClient(create_app(config, comfy=comfy, start_worker=False, config_path=toml)) as app_client:
        api, server = make_server(app_client.app)
        try:
            err = await call_err(server, "update_settings", {"changes": {"llm_log_text": True}})
            assert "Settings page" in err and "llm_log_text" in err
            assert app_client.app.state.config.llm_log_text is False and toml.read_bytes() == before
        finally:
            await api.close()
