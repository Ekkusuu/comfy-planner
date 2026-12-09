"""Provider backends with fake HTTP: request shapes per provider, thinking and JSON modes, error mapping, host allowlist, model lists."""
import httpx
import pytest

from app.llm.auth.oauth import Credentials
from app.llm.connections import Connection
from app.llm.errors import LlmError
from app.llm.net import check_url
from app.llm.providers import thinking
from app.llm.providers.base import ChatRequest
from app.llm.providers.gemini import openapi_schema
from app.llm.runtime import LlmRuntime
from tests.llm_fakes import Router, body, chat_answer, fake_store, sse

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["a"], "properties": {"a": {"type": "string", "maxLength": 5}}}
KEY = "key-" + "A1b2C3d4E5f6"            # made up
# catalogue provider id -> (vendor, how it is connected)
WAYS = {"openai": ("openai", "key"), "chatgpt": ("openai", "login"), "gemini": ("google", "key"), "gemini-login": ("google", "login"),
        "opencode-go": ("opencode-go", "key"), "opencode-zen": ("opencode-zen", "key"), "deepseek": ("deepseek", "key"),
        "openrouter": ("openrouter", "key"), "custom": ("custom", "key")}


class CodexConnection(Connection):
    """The older Codex login is in the backend but no provider offers it, so a test has to name it."""

    @property
    def provider(self):
        return "chatgpt-codex"


def mk(provider: str, **extra) -> Connection:
    if provider == "chatgpt-codex":
        return CodexConnection("openai", "login")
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




# ---------- chat completions ----------

async def test_openai_sends_a_strict_schema_reasoning_effort_and_the_stored_key(rt):
    p = mk("openai")
    with_key(rt, p)
    rt.router.add("POST", "https://api.openai.com/v1/chat/completions", chat_answer('{"a": "x"}'))
    reply = await rt.backend(p, "gpt-5-mini").complete(req("gpt-5-mini", "medium"))
    assert reply.text == '{"a": "x"}' and reply.finish == "stop"
    call = rt.router.calls[0]
    b = body(call)
    assert call.headers["authorization"] == f"Bearer {KEY}"
    assert b["response_format"] == {"type": "json_schema", "json_schema": {"name": "demo", "strict": True, "schema": SCHEMA}}
    assert b["reasoning_effort"] == "medium"
    assert not {"temperature", "max_tokens", "max_completion_tokens"} & set(b)          # the provider's own defaults apply


async def test_no_level_sends_no_reasoning_field(rt):
    p = mk("openai")
    with_key(rt, p)
    rt.router.add("POST", "https://api.openai.com/", chat_answer("{}"))
    await rt.backend(p, "gpt-5-mini").complete(req("gpt-5-mini", ""))
    assert "reasoning_effort" not in body(rt.router.calls[0])


async def test_key_from_a_named_environment_variable(rt, monkeypatch):
    monkeypatch.setenv("CP_TEST_OPENAI_KEY", KEY)
    p = mk("openai", method="env", env="CP_TEST_OPENAI_KEY")
    rt.router.add("POST", "https://api.openai.com/", chat_answer("{}"))
    await rt.backend(p, "gpt-4o").complete(req("gpt-4o"))
    assert rt.router.calls[0].headers["authorization"] == f"Bearer {KEY}"


async def test_no_key_is_a_login_error_and_nothing_is_sent(rt, monkeypatch):
    monkeypatch.delenv("CP_TEST_NO_SUCH_VAR", raising=False)
    p = mk("deepseek", method="env", env="CP_TEST_NO_SUCH_VAR")
    with pytest.raises(LlmError) as e:
        await rt.backend(p, "deepseek-chat").complete(req("deepseek-chat"))
    assert e.value.kind == "login" and "CP_TEST_NO_SUCH_VAR" in e.value.message and not rt.router.calls


async def test_the_civitai_variable_is_never_read_as_a_key(rt, monkeypatch):
    monkeypatch.setenv("CIVITAI_API_TOKEN", "civitai-" + "secret-value-123")
    p = Connection("openai", "env", "CIVITAI_API_TOKEN")          # refused when connecting; and if it is in the file anyway, it is not read
    with pytest.raises(LlmError):
        await rt.backend(p, "gpt-4o").complete(req("gpt-4o"))
    assert not rt.router.calls


async def test_deepseek_uses_json_object_with_the_schema_in_the_prompt(rt):
    p = mk("deepseek")
    with_key(rt, p)
    rt.router.add("POST", "https://api.deepseek.com/v1/chat/completions", chat_answer('{"a": "x"}'))
    await rt.backend(p, "deepseek-chat").complete(req("deepseek-chat", "off"))
    b = body(rt.router.calls[0])
    assert b["response_format"] == {"type": "json_object"} and b["thinking"] == {"type": "disabled"}
    assert "JSON Schema" in b["messages"][0]["content"] and '"maxLength": 5' in b["messages"][0]["content"] and b["messages"][0]["content"].startswith("sys")


async def test_openrouter_and_opencode_shapes(rt):
    p = mk("openrouter")
    with_key(rt, p)
    rt.router.add("POST", "https://openrouter.ai/api/v1/chat/completions", chat_answer("{}"))
    await rt.backend(p, "x/y").complete(req("x/y", "low"))
    assert body(rt.router.calls[-1])["reasoning"] == {"effort": "low"}
    g = mk("opencode-go")
    with_key(rt, g)
    rt.router.add("POST", "https://opencode.ai/inference/go/openai/v1/chat/completions", chat_answer("{}"))
    await rt.backend(g, "kimi-k2").complete(req("kimi-k2"))
    call = rt.router.calls[-1]
    assert call.headers["x-opencode-session"] == rt.session_id and call.headers["user-agent"].startswith("ComfyPlanner/")
    assert "reasoning_effort" not in body(call)


async def test_custom_server_on_this_pc_needs_no_key(rt):
    p = mk("custom", base_url="http://127.0.0.1:1234/v1")
    rt.router.add("POST", "http://127.0.0.1:1234/v1/chat/completions", chat_answer("{}"))
    await rt.backend(p, "local-model").complete(req("local-model"))
    assert "authorization" not in rt.router.calls[0].headers and not p.sends_off_pc


async def test_a_refused_response_format_steps_down_and_is_remembered(rt):
    p = mk("openrouter")
    with_key(rt, p)
    seen = []

    def answer(request):
        b = body(request)
        seen.append(b.get("response_format", {}).get("type"))
        if b.get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, json={"error": {"message": "response_format json_schema is not supported by this model"}})
        return chat_answer('{"a": "ok"}')
    rt.router.add("POST", "https://openrouter.ai/", answer)
    assert (await rt.backend(p, "m1").complete(req())).text == '{"a": "ok"}'
    assert seen == ["json_schema", "json_object"]
    await rt.backend(p, "m1").complete(req())
    assert seen[2:] == ["json_object"]                  # learned: the second call doesn't try the schema again
    rt.forget(p.vendor)
    await rt.backend(p, "m1").complete(req())
    assert seen[3:] == ["json_schema", "json_object"]


async def test_a_strict_schema_refused_for_missing_required_keys_steps_down(rt):
    p = mk("opencode-go")
    with_key(rt, p)
    seen = []

    def answer(request):
        b = body(request)
        seen.append(b.get("response_format", {}).get("type"))
        if b.get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, json={"error": {"message": "Upstream request failed: [invalid_request_error] 'required' is required to be "
                                                                  "supplied and to be an array including every key in properties. Missing 'hires'."}})
        return chat_answer('{"a": "ok"}')
    rt.router.add("POST", "https://opencode.ai/", answer)
    assert (await rt.backend(p, "m1").complete(req())).text == '{"a": "ok"}'
    assert seen == ["json_schema", "json_object"]


async def test_a_rejected_reasoning_field_is_dropped(rt):
    p = mk("openai")
    with_key(rt, p)

    def answer(request):
        if "reasoning_effort" in body(request):
            return httpx.Response(400, json={"error": {"message": "Unrecognized request argument supplied: reasoning_effort (reasoning is not supported)"}})
        return chat_answer("{}")
    rt.router.add("POST", "https://api.openai.com/", answer)
    await rt.backend(p, "gpt-5").complete(req("gpt-5", "high"))
    assert "reasoning_effort" not in body(rt.router.calls[-1])


@pytest.mark.parametrize("status,text,kind", [
    (401, '{"error": {"message": "Incorrect API key provided"}}', "login"),
    (403, "forbidden", "login"),
    (402, "{}", "quota"),
    (429, '{"error": {"message": "Rate limit reached"}}', "quota"),
    (429, '{"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}}', "quota"),
    (404, '{"error": {"message": "The model `nope` does not exist"}}', "model"),
    (500, "oops", "server")])
async def test_http_errors_become_clear_messages(rt, status, text, kind):
    p = mk("openai")
    with_key(rt, p)
    rt.router.add("POST", "https://api.openai.com/", httpx.Response(status, text=text))
    with pytest.raises(LlmError) as e:
        await rt.backend(p, "nope").complete(req("nope"))
    assert e.value.kind == kind and e.value.message


async def test_the_key_never_appears_in_an_error_message(rt):
    p = mk("openai")
    with_key(rt, p)
    rt.router.add("POST", "https://api.openai.com/", httpx.Response(401, json={"error": {"message": f"Incorrect API key provided: {KEY}."}}))
    with pytest.raises(LlmError) as e:
        await rt.backend(p, "gpt-4o").complete(req("gpt-4o"))
    assert KEY not in e.value.message and "Settings" in e.value.message


async def test_network_failure_refusal_and_truncation(rt):
    p = mk("openai")
    with_key(rt, p)
    backend = rt.backend(p, "gpt-4o")

    def down(request):
        raise httpx.ConnectError("boom")
    rt.router.add("POST", "https://api.openai.com/", down)
    with pytest.raises(LlmError) as e:
        await backend.complete(req("gpt-4o"))
    assert e.value.kind == "network"
    rt.router.routes.clear()
    rt.router.add("POST", "https://api.openai.com/", {"choices": [{"message": {"content": None, "refusal": "I can't help with that."}, "finish_reason": "stop"}]})
    with pytest.raises(LlmError) as e:
        await backend.complete(req("gpt-4o"))
    assert e.value.kind == "refused"
    rt.router.routes.clear()
    rt.router.add("POST", "https://api.openai.com/", chat_answer('{"a":', "length"))
    assert (await backend.complete(req("gpt-4o"))).finish == "length"
    rt.router.routes.clear()
    rt.router.add("POST", "https://api.openai.com/", chat_answer('<think>hmm</think>{"a": "x"}'))
    assert (await backend.complete(req("gpt-4o"))).text == '{"a": "x"}'


async def test_empty_model_is_a_config_error(rt):
    p = mk("openai")
    with_key(rt, p)
    with pytest.raises(LlmError) as e:
        await rt.backend(p).complete(req(""))
    assert e.value.kind == "config" and not rt.router.calls


# ---------- where credentials may go ----------

def test_check_url_allows_only_listed_hosts_over_https():
    hosts = {"api.openai.com"}
    check_url("https://api.openai.com/v1/x", hosts, "t")
    check_url("http://127.0.0.1:1234/v1", {"127.0.0.1"}, "t")
    for bad in ("https://evil.example/v1", "http://api.openai.com/v1", "https://user:pw@api.openai.com/", "https://api.openai.com.evil.example/", "ftp://api.openai.com/"):
        with pytest.raises(LlmError) as e:
            check_url(bad, hosts, "t")
        assert e.value.kind == "config"


async def test_a_redirect_to_another_host_is_refused_and_the_key_does_not_follow(rt):
    p = mk("openai")
    with_key(rt, p)
    rt.router.add("POST", "https://api.openai.com/", httpx.Response(307, headers={"location": "https://evil.example/steal"}))
    rt.router.add("POST", "https://evil.example/", chat_answer("{}"))
    with pytest.raises(LlmError) as e:
        await rt.backend(p, "gpt-4o").complete(req("gpt-4o"))
    assert e.value.kind == "config" and not rt.router.sent("https://evil.example")


async def test_a_redirect_within_the_allowed_hosts_is_followed_and_loops_end(rt):
    p = mk("openai")
    with_key(rt, p)
    rt.router.add("POST", "https://api.openai.com/v1/chat/completions", httpx.Response(307, headers={"location": "https://api.openai.com/v1/other"}))
    rt.router.add("POST", "https://api.openai.com/v1/other", chat_answer("{}"))
    await rt.backend(p, "gpt-4o").complete(req("gpt-4o"))
    assert rt.router.calls[-1].headers["authorization"] == f"Bearer {KEY}"
    rt.router.routes.clear()
    rt.router.add("POST", "https://api.openai.com/", httpx.Response(302, headers={"location": "https://api.openai.com/again"}))
    with pytest.raises(LlmError):
        await rt.backend(p, "gpt-4o").complete(req("gpt-4o"))


async def test_a_custom_server_sends_its_key_only_to_its_own_host(rt):
    p = mk("custom", base_url="https://models.example.com/v1")
    with_key(rt, p)
    assert p.allowed_hosts == frozenset({"models.example.com"})
    rt.router.add("POST", "https://models.example.com/v1/chat/completions", chat_answer("{}"))
    await rt.backend(p, "m").complete(req("m"))
    assert rt.router.calls[0].headers["authorization"] == f"Bearer {KEY}"


async def test_guarded_client_refuses_before_sending(rt):
    with pytest.raises(LlmError):
        await rt.http.send("GET", "https://evil.example/", hosts=frozenset({"api.openai.com"}), label="t", headers={"Authorization": "Bearer x"})
    assert not rt.router.calls


# ---------- Gemini ----------

async def test_gemini_api_key_uses_native_generate_content(rt):
    p = mk("gemini")
    with_key(rt, p)
    rt.router.add("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
                  {"candidates": [{"content": {"parts": [{"text": "thinking...", "thought": True}, {"text": '{"a": "x"}'}]}, "finishReason": "STOP"}]})
    reply = await rt.backend(p, "gemini-2.5-flash").complete(req("gemini-2.5-flash", "low"))
    assert reply.text == '{"a": "x"}'
    call = rt.router.calls[0]
    assert call.headers["x-goog-api-key"] == KEY and "authorization" not in call.headers
    gen = body(call)["generationConfig"]
    assert gen["responseMimeType"] == "application/json" and gen["thinkingConfig"] == {"thinkingBudget": 1024}
    assert gen["responseSchema"] == {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}}}      # keys Google doesn't know are dropped
    assert "temperature" not in gen and "maxOutputTokens" not in gen
    assert body(call)["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}] and "JSON Schema" in body(call)["systemInstruction"]["parts"][0]["text"]


def test_openapi_schema_keeps_property_names_even_when_they_look_like_keywords():
    out = openapi_schema({"type": "object", "properties": {"type": {"type": "string", "maxLength": 3}, "items": {"type": "array", "items": {"type": "string", "pattern": "x"}}}})
    assert out == {"type": "object", "properties": {"type": {"type": "string"}, "items": {"type": "array", "items": {"type": "string"}}}}


@pytest.mark.parametrize("data,kind", [
    ({"promptFeedback": {"blockReason": "SAFETY"}}, "refused"),
    ({"candidates": [{"finishReason": "SAFETY"}]}, "refused"),
    ({"candidates": []}, "refused")])
async def test_gemini_refusals(rt, data, kind):
    p = mk("gemini")
    with_key(rt, p)
    rt.router.add("POST", "https://generativelanguage.googleapis.com/", data)
    with pytest.raises(LlmError) as e:
        await rt.backend(p, "gemini-2.5-flash").complete(req("gemini-2.5-flash"))
    assert e.value.kind == kind


async def test_gemini_rejected_schema_falls_back_to_the_prompt(rt):
    p = mk("gemini")
    with_key(rt, p)
    seen = []

    def answer(request):
        gen = body(request)["generationConfig"]
        seen.append("responseSchema" in gen)
        if "responseSchema" in gen:
            return httpx.Response(400, json={"error": {"message": "Invalid JSON payload: unknown name responseSchema"}})
        return {"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "MAX_TOKENS"}]}
    rt.router.add("POST", "https://generativelanguage.googleapis.com/", answer)
    reply = await rt.backend(p, "gemini-2.5-flash").complete(req("gemini-2.5-flash"))
    assert seen == [True, False] and reply.finish == "length"


async def test_gemini_model_name_must_be_plain(rt):
    p = mk("gemini")
    with_key(rt, p)
    with pytest.raises(LlmError) as e:
        await rt.backend(p, "../../x").complete(req("../../x"))
    assert e.value.kind == "config" and not rt.router.calls


async def test_gemini_login_wraps_the_request_for_code_assist(rt):
    p = mk("gemini-login")
    sign_in(rt, "gemini-login", project_id="proj-123")
    rt.router.add("POST", "https://cloudcode-pa.googleapis.com/v1internal:generateContent",
                  {"response": {"candidates": [{"content": {"parts": [{"text": '{"a": "x"}'}]}, "finishReason": "STOP"}]}, "traceId": "t"})
    reply = await rt.backend(p, "gemini-2.5-pro").complete(req("gemini-2.5-pro", "high"))
    assert reply.text == '{"a": "x"}'
    call = rt.router.calls[0]
    b = body(call)
    assert call.headers["authorization"] == "Bearer ACCESS-1-abcdefgh" and call.headers["user-agent"].startswith("GeminiCLI/")
    assert b["project"] == "proj-123" and b["model"] == "gemini-2.5-pro" and b["user_prompt_id"]
    assert b["request"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 24576} and b["request"]["generationConfig"]["responseMimeType"] == "application/json"
    assert "contents" in b["request"] and "contents" not in b


async def test_gemini_login_without_a_login_says_so(rt):
    p = mk("gemini-login")
    with pytest.raises(LlmError) as e:
        await rt.backend(p, "gemini-2.5-pro").complete(req("gemini-2.5-pro"))
    assert e.value.kind == "login" and "Sign in" in e.value.message and not rt.router.calls


async def test_gemini_login_finds_its_project_and_keeps_it(rt):
    p = mk("gemini-login")
    sign_in(rt, "gemini-login")
    rt.router.add("POST", "https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist",
                  {"currentTier": {"id": "free-tier"}, "cloudaicompanionProject": "found-proj"})
    rt.router.add("POST", "https://cloudcode-pa.googleapis.com/v1internal:generateContent",
                  {"response": {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}})
    await rt.backend(p, "gemini-2.5-flash").complete(req("gemini-2.5-flash"))
    assert body(rt.router.calls[-1])["project"] == "found-proj"
    await rt.backend(p, "gemini-2.5-flash").complete(req("gemini-2.5-flash"))
    assert len(rt.router.sent("https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist")) == 1        # remembered in the stored login


# ---------- ChatGPT (Responses API) ----------

def text_events(*chunks, extra=()):
    return [*({"type": "response.output_text.delta", "delta": c} for c in chunks), *extra,
            {"type": "response.completed", "response": {"status": "completed"}}]


async def test_chatgpt_streams_a_responses_request(rt):
    p = mk("chatgpt")
    sign_in(rt, "chatgpt", client_id="client-1")
    rt.router.add("POST", "https://api.openai.com/v1/responses", sse(*text_events('{"a":', ' "x"}')))
    reply = await rt.backend(p, "gpt-5.6-luna").complete(req("gpt-5.6-luna", "low"))
    assert reply.text == '{"a": "x"}' and reply.finish == "stop"
    call = rt.router.calls[0]
    b = body(call)
    assert call.headers["authorization"] == "Bearer ACCESS-1-abcdefgh" and call.headers["session-id"] == rt.session_id
    assert "chatgpt-account-id" not in call.headers and "openai-beta" not in call.headers
    assert b["store"] is False and b["stream"] is True and b["instructions"] == "sys" and b["include"] == ["reasoning.encrypted_content"]
    assert b["reasoning"] == {"effort": "low"} and "max_output_tokens" not in b and "max_tokens" not in b and "temperature" not in b
    assert b["input"] == [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]}]
    assert b["text"]["format"] == {"type": "json_schema", "name": "demo", "strict": True, "schema": SCHEMA}


async def test_chatgpt_without_a_level_sends_no_reasoning(rt):
    p = mk("chatgpt")
    sign_in(rt, "chatgpt")
    rt.router.add("POST", "https://api.openai.com/v1/responses", sse(*text_events("{}")))
    await rt.backend(p, "gpt-5.6-luna").complete(req("gpt-5.6-luna"))
    assert "reasoning" not in body(rt.router.calls[0])


async def test_chatgpt_codex_uses_the_backend_address_headers_and_a_forced_tool(rt):
    p = mk("chatgpt-codex")
    sign_in(rt, "chatgpt-codex", account_id="acct-9")
    rt.router.add("POST", "https://chatgpt.com/backend-api/codex/responses", sse(
        {"type": "response.output_item.done", "item": {"type": "function_call", "name": "demo", "arguments": '{"a": "x"}'}},
        {"type": "response.completed", "response": {}}))
    reply = await rt.backend(p, "gpt-5.6-luna").complete(req("gpt-5.6-luna", "high"))
    assert reply.text == '{"a": "x"}'
    call = rt.router.calls[0]
    b = body(call)
    assert call.headers["chatgpt-account-id"] == "acct-9" and call.headers["openai-beta"] == "responses=experimental"
    assert b["tools"][0]["name"] == "demo" and b["tools"][0]["parameters"] == SCHEMA and b["tool_choice"] == {"type": "function", "name": "demo"}
    assert "text" not in b and b["reasoning"] == {"effort": "high"}


async def test_chatgpt_steps_down_from_json_schema_to_a_forced_tool(rt):
    p = mk("chatgpt")
    sign_in(rt, "chatgpt")
    seen = []

    def answer(request):
        b = body(request)
        seen.append("text" if "text" in b else "tool" if "tools" in b else "plain")
        if "text" in b:
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: text.format"}})
        return sse({"type": "response.function_call_arguments.done", "arguments": '{"a": "y"}'}, {"type": "response.completed", "response": {}})
    rt.router.add("POST", "https://api.openai.com/", answer)
    assert (await rt.backend(p, "gpt-5.6-luna").complete(req("gpt-5.6-luna"))).text == '{"a": "y"}' and seen == ["text", "tool"]


async def test_chatgpt_errors_in_the_stream_and_cut_off_answers(rt):
    p = mk("chatgpt")
    sign_in(rt, "chatgpt")
    backend = rt.backend(p, "m")
    rt.router.add("POST", "https://api.openai.com/", sse({"type": "response.failed", "response": {"error": {"code": "rate_limit_exceeded", "message": "slow down"}}}))
    with pytest.raises(LlmError) as e:
        await backend.complete(req("m"))
    assert e.value.kind == "quota"
    rt.router.routes.clear()
    rt.router.add("POST", "https://api.openai.com/", sse({"type": "response.output_text.delta", "delta": '{"a":'},
                                                         {"type": "response.incomplete", "response": {"incomplete_details": {"reason": "max_output_tokens"}}}))
    assert (await backend.complete(req("m"))).finish == "length"
    rt.router.routes.clear()
    rt.router.add("POST", "https://api.openai.com/", sse({"type": "response.refusal.done", "refusal": "no"}, {"type": "response.completed", "response": {}}))
    with pytest.raises(LlmError) as e:
        await backend.complete(req("m"))
    assert e.value.kind == "refused"
    rt.router.routes.clear()
    rt.router.add("POST", "https://api.openai.com/", httpx.Response(429, json={"error": {"message": "You exceeded your current quota"}}))
    with pytest.raises(LlmError) as e:
        await backend.complete(req("m"))
    assert e.value.kind == "quota"


async def test_chatgpt_401_refreshes_the_token_once_and_replays(rt):
    p = mk("chatgpt")
    rt.store.save("login-chatgpt", Credentials("OLD-access-token", "REFRESH-1-abcdefgh", 9e12, client_id="c1").to_dict())
    rt.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token", {"access_token": "NEW-access-token", "refresh_token": "REFRESH-2-abcdefgh", "expires_in": 3600})

    def answer(request):
        if request.headers["authorization"] == "Bearer OLD-access-token":
            return httpx.Response(401, json={"error": {"message": "expired"}})
        return sse(*text_events("{}"))
    rt.router.add("POST", "https://api.openai.com/v1/responses", answer)
    assert (await rt.backend(p, "m").complete(req("m"))).text == "{}"
    assert rt.store.load("login-chatgpt")["refresh"] == "REFRESH-2-abcdefgh"


# ---------- model lists ----------

def models_dev(router, data=None):
    router.add("GET", "https://models.dev/api.json", data if data is not None else {})


async def test_model_lists_come_live_are_cached_briefly_and_filtered(rt):
    p = mk("openai")
    with_key(rt, p)
    models_dev(rt.router)
    rt.router.add("GET", "https://api.openai.com/v1/models", {"data": [{"id": "gpt-4o"}, {"id": "text-embedding-3-small"}, {"id": "gpt-5-mini"}, {"id": "whisper-1"}]})
    first = await rt.models.get(p)
    assert [m["id"] for m in first["models"]] == ["gpt-4o", "gpt-5-mini"] and first["source"] == "live"
    assert rt.router.sent("https://api.openai.com/v1/models")[0].headers["authorization"] == f"Bearer {KEY}"
    assert await rt.models.get(p) is first and len(rt.router.sent("https://api.openai.com/")) == 1
    await rt.models.get(p, refresh=True)
    assert len(rt.router.sent("https://api.openai.com/")) == 2


async def test_gemini_and_custom_model_lists(rt):
    g = mk("gemini")
    with_key(rt, g)
    models_dev(rt.router)
    rt.router.add("GET", "https://generativelanguage.googleapis.com/v1beta/models", {"models": [
        {"name": "models/gemini-2.5-pro", "displayName": "Gemini 2.5 Pro", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]}]})
    out = await rt.models.get(g)
    assert [m["id"] for m in out["models"]] == ["gemini-2.5-pro"] and rt.router.sent("https://generativelanguage")[0].headers["x-goog-api-key"] == KEY
    c = mk("custom", base_url="https://models.example.com/v1")
    rt.router.add("GET", "https://models.example.com/v1/models", {"data": [{"id": "z"}, {"id": "a"}]})
    out = await rt.models.get(c)
    assert [m["id"] for m in out["models"]] == ["a", "z"] and all(m["thinking"] is None for m in out["models"])      # nothing is known about a custom server


async def test_model_list_errors_are_mapped(rt):
    p = mk("deepseek")
    with_key(rt, p)
    models_dev(rt.router)
    rt.router.add("GET", "https://api.deepseek.com/v1/models", httpx.Response(401, text="no"))
    with pytest.raises(LlmError) as e:
        await rt.models.get(p)
    assert e.value.kind == "login"


async def test_a_key_that_is_being_checked_is_used_and_not_kept(rt):
    p = mk("openai")
    models_dev(rt.router)
    rt.router.add("GET", "https://api.openai.com/v1/models", {"data": [{"id": "gpt-4o"}]})
    await rt.models.get(p, refresh=True, key=KEY)
    assert rt.router.sent("https://api.openai.com/")[0].headers["authorization"] == f"Bearer {KEY}"
    with pytest.raises(LlmError):                          # nothing was saved and nothing was cached: without a stored key it can't ask again
        await rt.models.get(p)


async def test_subscription_model_lists(rt):
    models_dev(rt.router)
    chat = mk("chatgpt")
    sign_in(rt, "chatgpt")
    out = await rt.models.get(chat)                      # no list of the expected shape: the known names, and it says so
    assert out["source"] == "known" and out["models"] and out["message"]
    gem = mk("gemini-login")
    sign_in(rt, "gemini-login", project_id="proj-1")
    rt.router.add("POST", "https://cloudcode-pa.googleapis.com/v1internal:retrieveUserQuota", {"buckets": [{"modelId": "gemini-2.5-pro"}, {"modelId": "gemini-2.5-flash"}, {"modelId": "gemini-2.5-pro"}]})
    out = await rt.models.get(gem)
    assert [m["id"] for m in out["models"]] == ["gemini-2.5-flash", "gemini-2.5-pro"] and out["source"] == "live"
    rt.models.invalidate()
    rt.router.routes.clear()
    models_dev(rt.router)
    rt.router.add("POST", "https://cloudcode-pa.googleapis.com/", httpx.Response(500, text="x"))
    out = await rt.models.get(gem, refresh=True)
    assert out["source"] == "known" and out["message"]


# ---------- strict schemas ----------

def test_strict_schema_makes_optional_fields_required_but_nullable():
    import json
    from pathlib import Path
    from app.llm.providers.base import strict_schema
    card = json.loads(Path("config/schemas/workflow_card.json").read_text(encoding="utf-8"))
    strict = strict_schema(card)
    settings = strict["properties"]["settings"]
    assert set(settings["required"]) == set(settings["properties"])            # 'hires' was optional
    assert settings["properties"]["hires"] == {"anyOf": [card["properties"]["settings"]["properties"]["hires"], {"type": "null"}]}
    assert strict["properties"]["purpose"] == card["properties"]["purpose"]     # required fields are left alone
    assert card["properties"]["settings"]["required"] == ["cfg", "steps", "samplers", "schedulers", "sizes", "pixel_budget"]   # not changed in place

    def objects(n):
        if isinstance(n, dict):
            if isinstance(n.get("properties"), dict):
                yield n
            for v in n.values():
                yield from objects(v)
        elif isinstance(n, list):
            for v in n:
                yield from objects(v)
    for schema_file in Path("config/schemas").glob("*.json"):
        for node in objects(strict_schema(json.loads(schema_file.read_text(encoding="utf-8")))):
            assert set(node["required"]) == set(node["properties"]) and node["additionalProperties"] is False, schema_file.name


def test_drop_nulls_removes_the_fields_left_out():
    from app.llm.providers.base import drop_nulls
    assert drop_nulls('{"a": 1, "s": {"hires": null, "b": [ {"c": null, "d": 2} ]}}') == '{"a": 1, "s": {"b": [{"d": 2}]}}'
    assert drop_nulls("not json") == "not json"


async def test_opencode_go_gets_a_strict_schema_it_accepts_and_the_null_is_dropped(rt):
    p = mk("opencode-go")
    with_key(rt, p)
    loose = {"type": "object", "additionalProperties": False, "required": ["a"],
             "properties": {"a": {"type": "string"}, "extra": {"type": "string"}}}
    sent = []

    def answer(request):
        sent.append(body(request)["response_format"]["json_schema"]["schema"])
        return chat_answer('{"a": "ok", "extra": null}')
    rt.router.add("POST", "https://opencode.ai/", answer)
    r = req()
    r.schema = loose
    assert (await rt.backend(p, "m1").complete(r)).text == '{"a": "ok"}'
    assert sent[0]["required"] == ["a", "extra"]
