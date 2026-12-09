"""A remote profile in use: the client's contract, logs and records, the GPU lease, a whole planning run, and the MCP tools."""
import json
import logging

import httpx
import pytest

from app.gpu import GpuLease
from app.llm.client import LlmClient
from app.llm.profiles import parse
from app.llm.runtime import LlmRuntime
from app.logs import close_logging, setup_logging
from tests.llm_fakes import Router, chat_answer, fake_store
from tests.test_gpu import FakeFreeComfy, FakeServer, FakeWorker, Recorder
from tests.test_llm_client import task  # noqa: F401  (the 'demo' task fixture)
from tests.test_mcp_server import call_err, call_ok, make_server, mcp_env  # noqa: F401
from tests.test_planning_flow import app  # noqa: F401  (the planning app fixture)

KEY = "key-" + "Mm4Kq9Zt7Wx2"


def remote(config, **over):
    config.llm_profiles = [parse({"id": "go", "name": "OpenCode Go", "provider": "opencode-go", "model": "kimi-k2", **over})]
    config.llm_active = "go"
    return config


@pytest.fixture
async def llm_client(config, task, tmp_path):
    router = Router()
    runtime = LlmRuntime(config, router.transport(), fake_store(tmp_path))
    runtime.store.save("key-go", {"api_key": KEY})
    remote(config)
    c = LlmClient(config, httpx.MockTransport(lambda r: httpx.Response(500, text="the local server must not be called")), runtime)
    c.router = router
    yield c
    await c.close()
    await runtime.close()


# ---------- the client ----------

async def test_a_remote_profile_keeps_the_clients_contract(llm_client):
    llm_client.router.add("POST", "https://opencode.ai/", chat_answer('{"name": "a", "family": "Anima"}'))
    result = await llm_client.call("demo", {"facts": "f", "text": "t"}, {"family": ["Anima"]})
    assert result == {"name": "a", "family": "Anima"}
    body = json.loads(llm_client.router.calls[0].content)
    assert body["model"] == "kimi-k2" and body["response_format"]["json_schema"]["schema"]["properties"]["family"]["enum"] == ["Anima"]
    assert llm_client.router.calls[0].headers["authorization"] == f"Bearer {KEY}"


async def test_an_invalid_remote_reply_is_retried_once_with_the_error(llm_client):
    replies = iter(['{"name": "a"}', '{"name": "a", "family": "Anima"}'])
    llm_client.router.add("POST", "https://opencode.ai/", lambda r: chat_answer(next(replies)))
    result = await llm_client.call("demo", {"facts": "f", "text": "t"})
    assert result["family"] == "Anima" and len(llm_client.router.calls) == 2
    retry = json.loads(llm_client.router.calls[1].content)["messages"]
    assert retry[-2]["role"] == "assistant" and "not valid" in retry[-1]["content"]


@pytest.mark.parametrize("answer,words", [
    (httpx.Response(401, text="no"), "API key"), (httpx.Response(429, text="slow down"), "rate limit"),
    (httpx.Response(404, json={"error": {"message": "model not found"}}), "model"), (httpx.Response(500, text="x"), "problem")])
async def test_provider_errors_become_needs_attention_with_a_clear_message(llm_client, answer, words):
    llm_client.router.add("POST", "https://opencode.ai/", answer)
    result = await llm_client.call("demo", {"facts": "f", "text": "t"})
    assert result["needs_attention"] and words.lower() in result["error"].lower()
    assert len(llm_client.router.calls) == 1                              # no retry for a provider problem


async def test_a_dead_network_is_needs_attention(llm_client):
    def down(request):
        raise httpx.ConnectError("offline")
    llm_client.router.add("POST", "https://opencode.ai/", down)
    result = await llm_client.call("demo", {"facts": "f", "text": "t"})
    assert result["needs_attention"] and "reach" in result["error"]


async def test_the_local_profile_is_unchanged_when_active(config, task, tmp_path):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json=chat_answer('{"name": "a", "family": "Anima"}'))
    runtime = LlmRuntime(config, httpx.MockTransport(lambda r: httpx.Response(500)), fake_store(tmp_path))
    c = LlmClient(config, httpx.MockTransport(handler), runtime)
    config.llm_profiles = [parse({"id": "go", "name": "Go", "provider": "opencode-go", "model": "m"})]          # exists, but local is active
    assert (await c.call("demo", {"facts": "f", "text": "t"}))["family"] == "Anima" and seen == ["/v1/chat/completions"]
    await c.close()
    await runtime.close()


# ---------- logs and records ----------

async def test_llm_calls_log_names_profile_and_model_and_hides_secrets(llm_client, config, tmp_path):
    logs = tmp_path / "logs"
    setup_logging(logs)
    try:
        llm_client.router.add("POST", "https://opencode.ai/", chat_answer(f'{{"name": "Authorization: Bearer {KEY}", "family": "Anima"}}'))
        await llm_client.call("demo", {"facts": "f", "text": f"my key is {KEY} and x-goog-api-key: AIzaSyA1234567890abcdefghijklmnopqrstu"})
    finally:
        close_logging()
    text = (logs / "llm-calls.log").read_text(encoding="utf-8")
    assert "model OpenCode Go · kimi-k2" in text and "demo" in text
    assert KEY not in text and "AIzaSyA1234567890" not in text and "***" in text


async def test_the_app_log_redacts_too(tmp_path):
    logs = tmp_path / "logs"
    setup_logging(logs)
    try:
        logging.getLogger("llm").warning("request failed: Authorization: Bearer %s", KEY)
    finally:
        close_logging()
    assert KEY not in (logs / "planner.log").read_text(encoding="utf-8")


# ---------- the GPU ----------

def lease_for(config):
    rec = Recorder()
    return rec, GpuLease(FakeWorker(rec), FakeFreeComfy(rec), FakeServer(rec), config)


async def test_a_remote_profile_takes_no_gpu_and_does_not_pause_the_queue(config):
    rec, lease = lease_for(remote(config))
    async with lease:
        assert lease.active
    assert rec.calls == [] and not lease.active and not lease.kept
    async with lease.session() as held:
        assert held.active
    assert rec.calls == []


async def test_remote_sessions_still_take_turns(config):
    import asyncio
    rec, lease = lease_for(remote(config))
    order = []

    async def holder(name, hold):
        async with lease:
            order.append(f"{name} in")
            await asyncio.sleep(hold)
            order.append(f"{name} out")
    await asyncio.gather(holder("a", 0.05), holder("b", 0))
    assert order == ["a in", "a out", "b in", "b out"]


async def test_local_still_does_everything_in_order(config):
    rec, lease = lease_for(config)
    async with lease:
        pass
    assert rec.calls == ["worker.hold", "comfy.free", "server.start", "server.stop", "worker.release"]


async def test_switching_to_remote_stops_a_server_that_was_kept_loaded(config):
    config.llm_keep_loaded_seconds = 60
    rec, lease = lease_for(config)

    class Running(FakeServer):
        running = True
    lease.server = Running(rec)
    lease.worker.has_work = lambda: False
    async with lease:
        pass
    assert lease.kept and rec.calls[-1] == "worker.release"
    remote(config)
    async with lease:
        pass
    assert rec.calls[-1] == "server.stop" and not lease.kept
    await lease.close()


# ---------- planning with a remote profile ----------

def test_a_whole_plan_on_a_remote_profile_uses_neither_the_gpu_nor_the_local_server(app):
    st = app.state
    st.llm_runtime.store = fake_store(st.config.data_dir.parent)
    st.llm_runtime.store.save("key-go", {"api_key": KEY})
    st.llm_runtime.http._client = httpx.AsyncClient(transport=httpx.MockTransport(app.llama), follow_redirects=False)      # the fake llama answers the provider too
    assert app.client.post("/api/llm/profiles", json={"id": "go", "name": "OpenCode Go", "provider": "opencode-go", "model": "kimi-k2"}).status_code == 200
    assert app.client.put("/api/llm/active", json={"profile": "go"}).status_code == 200
    app.two_jobs()
    plan = app.plan()
    assert plan["status"] == "done" and len(plan["job_ids"]) == 2
    assert plan["model"] == "OpenCode Go · kimi-k2"                                           # the record names profile and model
    assert app.llama.requests and "server.start" not in app.rec.calls and "worker.hold" not in app.rec.calls and "comfy.free" not in app.rec.calls
    assert all(call.startswith("llm:") for call in app.rec.calls)
    # and back on Local everything is as before
    app.client.put("/api/llm/active", json={"profile": "local"})
    app.rec.calls.clear()
    plan = app.plan()
    assert plan["status"] == "done" and plan["model"] == "gemma" and app.rec.calls[0] == "worker.hold" and "server.start" in app.rec.calls


# ---------- MCP ----------

async def test_mcp_shows_profiles_without_secrets_and_may_only_switch_the_active_one(mcp_env):
    env = mcp_env
    client = env["client"]
    st = client.app.state
    st.llm_runtime.store = fake_store(env["toml"].parent)
    client.post("/api/llm/profiles", json={"id": "ds", "name": "DeepSeek", "provider": "deepseek", "model": "deepseek-chat", "api_key_env": "DEEPSEEK_API_KEY"})
    client.put("/api/llm/profiles/ds/key", json={"api_key": KEY})
    api, server = make_server(client.app)
    try:
        out = await call_ok(server, "get_settings", {})
        s = out["settings"]
        assert s["llm_active"] == "local" and s["llm_sends_data_off_pc"] is False
        assert [p["id"] for p in s["llm_profiles"]] == ["local", "ds"] and s["llm_profiles"][1]["key"]["source"] == "stored"
        assert KEY not in json.dumps(out) and "llm_profiles" in out["cannot_change"]
        # profiles themselves: refused
        err = await call_err(server, "update_settings", {"changes": {"llm_profiles": []}})
        assert "Settings page" in err and len(st.config.llm_profiles) == 1
        # switching: allowed, applied at once, and says where it runs now
        sw = await call_ok(server, "update_settings", {"changes": {"llm_active": "ds"}})
        assert sw["changed"] == ["llm_active"] and sw["settings"] == {"llm_active": "ds"} and "leave this PC" in sw["note"] and sw["restart_needed"] is False
        assert st.config.active_profile.id == "ds"
        assert (await call_ok(server, "get_settings", {}))["settings"]["llm_sends_data_off_pc"] is True
        assert "no LLM profile" in await call_err(server, "update_settings", {"changes": {"llm_active": "nope"}})
        back = await call_ok(server, "update_settings", {"changes": {"llm_active": "local"}})
        assert "this PC" in back["note"]
    finally:
        await api.close()
