"""The /api/llm routes: connecting providers, the model in use, model lists and the sign-in routes (fake providers only)."""
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import CONFIG_PATH, load_config
from app.gpu import GpuLease
from app.main import create_app
from tests.llm_fakes import Router, fake_store, jwt

EXAMPLE = CONFIG_PATH.with_name("app.example.toml")
KEY = "key-" + "Zx81Pq33LmN0"
ACCESS = "ACCESS-routes-1234567890"
REFRESH = "REFRESH-routes-1234567890"
CATALOGUE = {
    "openai": {"models": {"gpt-5.2": {"reasoning": True, "reasoning_options": [{"type": "effort", "values": ["none", "low", "medium", "high", "xhigh"]}]},
                          "gpt-4o": {"reasoning": False}}},
    "deepseek": {"models": {"deepseek-chat": {"reasoning": True, "reasoning_options": [{"type": "toggle"}]}}},
}


class Env:
    def __init__(self, client, router, store, opened, toml):
        self.c, self.router, self.store, self.opened, self.toml = client, router, store, opened, toml

    def lists(self, vendor="openai"):
        """The model list routes of the fake providers."""
        self.router.add("GET", "https://api.openai.com/v1/models", {"data": [{"id": "gpt-5.2"}, {"id": "gpt-4o"}]})
        self.router.add("GET", "https://api.deepseek.com/v1/models", {"data": [{"id": "deepseek-chat"}]})

    def connect(self, vendor="openai", **body):
        return self.c.post("/api/llm/connections", json={"vendor": vendor, "method": "key", "api_key": KEY, **body})

    def saved_connections(self) -> int:
        return sum(1 for l in self.toml.read_text(encoding="utf-8").splitlines() if l.startswith("[[llm.connections]]"))

    def everything_said(self) -> str:
        return json.dumps(self.c.get("/api/config").json()) + json.dumps(self.c.get("/api/llm").json()) + json.dumps(self.c.get("/api/llm/models").json())


@pytest.fixture
def env(tmp_path, comfy):
    toml = tmp_path / "app.toml"
    toml.write_bytes(EXAMPLE.read_bytes())
    config = load_config(toml)
    config.data_dir = tmp_path / "data"
    config.embeddings_enabled = False
    router, opened, store = Router(), [], fake_store(tmp_path)
    router.add("GET", "https://models.dev/api.json", CATALOGUE)
    app = create_app(config, comfy=comfy, start_worker=False, config_path=toml, provider_transport=router.transport(), secret_store=store,
                     browser_opener=lambda url: opened.append(url) or True)
    with TestClient(app) as client:
        e = Env(client, router, store, opened, toml)
        e.lists()
        yield e


# ---------- the provider list ----------

def test_the_provider_list_has_local_first_and_each_providers_ways_to_connect(env):
    data = env.c.get("/api/llm").json()
    rows = {p["id"]: p for p in data["providers"]}
    assert [p["id"] for p in data["providers"]][0] == "local" and set(rows) == {"local", "openai", "google", "opencode-go", "opencode-zen", "deepseek", "openrouter", "custom"}
    assert rows["local"]["built_in"] and rows["local"]["connected"] and rows["local"]["connection"] is None
    assert [(m["kind"], m["provider"]) for m in rows["openai"]["methods"]] == [("login", "chatgpt"), ("key", "openai")]        # the older Codex login is not offered
    assert [(m["kind"], m["provider"]) for m in rows["google"]["methods"]] == [("login", "gemini-login"), ("key", "gemini")]
    assert all(m["kind"] == "key" for k in ("opencode-go", "opencode-zen", "deepseek", "openrouter", "custom") for m in rows[k]["methods"])
    assert rows["openai"]["methods"][1]["env_hint"] == "OPENAI_API_KEY" and rows["custom"]["methods"][0]["needs_base_url"] and rows["custom"]["methods"][0]["key_optional"]
    assert not any(p["connected"] for p in data["providers"] if not p["built_in"])
    assert data["active"]["provider"] == "local" and data["active"]["sends_off_pc"] is False
    cfg = env.c.get("/api/config").json()
    assert cfg["llm_active"] == "local" and cfg["llm_sends_data_off_pc"] is False and cfg["llm_model"] == "gemma" and cfg["llm_connections"] == []
    assert "llm_temperature" not in cfg and "llm_max_tokens" not in cfg and "llm_profiles" not in cfg


# ---------- connecting ----------

def test_connecting_with_a_key_stores_it_encrypted_checks_it_and_never_shows_it(env):
    res = env.connect(api_key=f"  {KEY}  ")
    assert res.status_code == 200, res.text
    row = res.json()
    assert row["connected"] and row["connection"]["method"] == "key" and row["detail"] == "API key" and row["connection"]["ready"]
    assert KEY not in env.everything_said() and KEY not in res.text
    assert env.router.sent("https://api.openai.com/v1/models")[0].headers["authorization"] == f"Bearer {KEY}"           # checked by asking for the model list
    assert KEY.encode() not in (env.store.folder / "key-openai.bin").read_bytes() and env.store.load("key-openai") == {"api_key": KEY}
    text = env.toml.read_text(encoding="utf-8")
    assert KEY not in text and env.saved_connections() == 1 and 'vendor = "openai"' in text
    assert [c.vendor for c in load_config(env.toml).llm_connections] == ["openai"]                                   # a restart sees it
    rows = env.c.get("/api/llm").json()["providers"]
    assert [p["id"] for p in rows][:2] == ["local", "openai"] and rows[1]["connected"]                               # connected ones come first
    assert env.c.get("/api/config").json()["llm_connections"] == [{"provider": "openai", "label": "OpenAI", "method": "key", "method_label": "API key", "ready": True}]


def test_a_key_the_provider_refuses_is_not_saved(env):
    env.router.routes.insert(0, ("GET", "https://api.openai.com/", httpx.Response(401, json={"error": {"message": f"Incorrect API key provided: {KEY}"}})))
    res = env.connect()
    assert res.status_code == 409 and res.json()["kind"] == "login" and KEY not in res.text
    assert not env.store.exists("key-openai") and env.saved_connections() == 0
    assert not env.c.get("/api/llm").json()["providers"][1]["connected"]
    env.router.routes.insert(0, ("GET", "https://api.openai.com/", httpx.Response(500, text="down")))
    assert env.connect().status_code == 502 and not env.store.exists("key-openai")


def test_bad_input_is_422_with_the_fields(env):
    for bad in ("short", "has space in it 12345", "", None, 5, "line\nbreak12345"):
        res = env.connect(api_key=bad)
        assert res.status_code == 422 and "api_key" in res.json()["errors"], bad
    assert env.c.post("/api/llm/connections", json={"vendor": "openai", "method": "key"}).status_code == 422             # a key is needed
    assert env.c.post("/api/llm/connections", json={"vendor": "local", "method": "key", "api_key": KEY}).status_code == 422
    assert env.c.post("/api/llm/connections", json={"vendor": "nope", "method": "key", "api_key": KEY}).status_code == 422
    assert env.c.post("/api/llm/connections", json={"vendor": "deepseek", "method": "login"}).status_code == 422
    assert env.c.post("/api/llm/connections", json={"vendor": "openai", "method": "env", "env": "OPENAI_API_KEY", "api_key": KEY}).status_code == 422
    assert env.connect("custom", base_url="http://models.example.com/v1").status_code == 422
    assert not env.router.sent("https://api.openai.com")
    assert env.c.put("/api/config", json={"llm_connections": []}).status_code == 422


def test_a_key_from_a_named_environment_variable(env, monkeypatch):
    monkeypatch.setenv("CP_ROUTE_TEST_KEY", KEY)
    res = env.c.post("/api/llm/connections", json={"vendor": "openai", "method": "env", "env": "CP_ROUTE_TEST_KEY"})
    assert res.status_code == 200 and res.json()["detail"] == "Environment variable CP_ROUTE_TEST_KEY" and not env.store.exists("key-openai")
    assert env.router.sent("https://api.openai.com/v1/models")[0].headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in env.everything_said() and KEY not in env.toml.read_text(encoding="utf-8") and 'env = "CP_ROUTE_TEST_KEY"' in env.toml.read_text(encoding="utf-8")


def test_an_unset_variable_and_the_civitai_variable_are_refused(env, monkeypatch):
    monkeypatch.delenv("CP_ROUTE_NO_SUCH", raising=False)
    res = env.c.post("/api/llm/connections", json={"vendor": "openai", "method": "env", "env": "CP_ROUTE_NO_SUCH"})
    assert res.status_code == 422 and "env" in res.json()["errors"]
    monkeypatch.setenv("CIVITAI_API_TOKEN", "civitai-" + "secret-value-123")
    res = env.c.post("/api/llm/connections", json={"vendor": "openai", "method": "env", "env": "CIVITAI_API_TOKEN"})
    assert res.status_code == 422 and "Civitai" in res.json()["errors"]["env"]
    assert not env.router.sent("https://api.openai.com") and "civitai-secret" not in env.everything_said()


def test_a_custom_server_takes_an_address_and_an_optional_key(env):
    env.router.add("GET", "https://models.example.com/v1/models", {"data": [{"id": "m1"}]})
    env.router.add("GET", "http://127.0.0.1:1234/v1/models", {"data": [{"id": "local-m"}]})
    res = env.c.post("/api/llm/connections", json={"vendor": "custom", "method": "key", "base_url": "http://127.0.0.1:1234/v1"})
    assert res.status_code == 200 and res.json()["connection"]["base_url"] == "http://127.0.0.1:1234/v1" and "authorization" not in env.router.sent("http://127.0.0.1")[0].headers
    assert env.c.get("/api/llm").json()["active"]["sends_off_pc"] is False
    res = env.connect("custom", base_url="https://models.example.com/v1")
    assert res.status_code == 200 and res.json()["detail"] == "models.example.com/v1 · API key" and env.store.exists("key-custom")
    assert env.router.sent("https://models.example.com")[0].headers["authorization"] == f"Bearer {KEY}"
    again = env.c.post("/api/llm/connections", json={"vendor": "custom", "method": "key", "base_url": "https://models.example.com/v1"})
    assert again.status_code == 200 and not env.store.exists("key-custom")                  # connected again without a key: the old one is not kept


def test_connecting_again_another_way_replaces_the_first_and_removes_what_it_left(env, monkeypatch):
    env.connect()
    assert env.store.exists("key-openai")
    monkeypatch.setenv("CP_ROUTE_TEST_KEY", KEY)
    env.c.post("/api/llm/connections", json={"vendor": "openai", "method": "env", "env": "CP_ROUTE_TEST_KEY"})
    assert not env.store.exists("key-openai")
    assert [(c.vendor, c.method) for c in load_config(env.toml).llm_connections] == [("openai", "env")]


def test_disconnecting_deletes_the_key_and_falls_back_to_local(env):
    env.connect()
    assert env.c.put("/api/llm/active", json={"provider": "openai", "model": "gpt-5.2"}).status_code == 200
    res = env.c.delete("/api/llm/connections/openai")
    assert res.status_code == 200 and res.json()["connected"] is False and not env.store.exists("key-openai")
    assert env.c.get("/api/llm").json()["active"]["provider"] == "local" and load_config(env.toml).llm_connections == []
    assert env.c.delete("/api/llm/connections/openai").status_code == 404 and env.c.delete("/api/llm/connections/local").status_code == 404


def test_the_provider_in_use_is_not_disconnected_while_planning_runs(env, monkeypatch):
    env.connect()
    env.c.put("/api/llm/active", json={"provider": "openai", "model": "gpt-5.2"})
    monkeypatch.setattr(GpuLease, "active", property(lambda self: True))
    assert env.c.delete("/api/llm/connections/openai").status_code == 409 and env.store.exists("key-openai")


# ---------- models and the model in use ----------

def test_models_of_every_connected_provider_grouped_with_their_thinking(env):
    env.connect()
    env.connect("deepseek")
    groups = {g["id"]: g for g in env.c.get("/api/llm/models").json()["groups"]}
    assert list(groups) == ["local", "openai", "deepseek"] and [m["id"] for m in groups["local"]["models"]] == ["gemma", "qwen"]
    openai = {m["id"]: m for m in groups["openai"]["models"]}
    assert openai["gpt-5.2"]["thinking"] == {"levels": ["none", "low", "medium", "high", "xhigh"], "default": ""} and openai["gpt-4o"]["thinking"] is None
    assert groups["deepseek"]["models"][0]["thinking"]["levels"] == ["off", "on"] and groups["local"]["models"][0]["thinking"] is None
    assert KEY not in env.everything_said()


def test_a_provider_whose_list_fails_is_reported_not_fatal(env):
    env.connect()
    env.connect("deepseek")
    env.router.routes.insert(0, ("GET", "https://api.openai.com/", httpx.Response(429, text="slow")))
    groups = {g["id"]: g for g in env.c.get("/api/llm/models", params={"refresh": "true"}).json()["groups"]}
    assert groups["openai"]["models"] == [] and groups["openai"]["error"] and groups["deepseek"]["models"] and groups["local"]["models"]


def test_the_catalogue_is_asked_for_without_any_key(env):
    env.connect()
    env.c.get("/api/llm/models", params={"refresh": "true"})
    sent = env.router.sent("https://models.dev/")
    assert sent and not any({"authorization", "x-api-key", "cookie"} & set(r.headers) for r in sent) and not any(KEY in str(r.url) or KEY.encode() in r.content for r in sent)


def test_choosing_the_model_in_use_applies_at_once_and_is_remembered(env):
    env.connect()
    res = env.c.put("/api/llm/active", json={"provider": "openai", "model": "gpt-5.2", "thinking": "high"})
    assert res.status_code == 200 and res.json()["active"]["label"] == "OpenAI · gpt-5.2" and res.json()["active"]["sends_off_pc"] is True
    live = env.c.app.state.config
    assert live.active.vendor == "openai" and live.active.thinking == "high" and live.llm_label == "OpenAI · gpt-5.2"        # the live config: no restart
    text = env.toml.read_text(encoding="utf-8")
    assert 'active = "openai"' in text and 'active_model = "gpt-5.2"' in text and 'active_thinking = "high"' in text and KEY not in text
    cfg = env.c.get("/api/config").json()
    assert (cfg["llm_active"], cfg["llm_active_model"], cfg["llm_active_thinking"], cfg["llm_sends_data_off_pc"]) == ("openai", "gpt-5.2", "high", True)
    env.c.put("/api/llm/active", json={"provider": "openai", "model": "gpt-4o"})                  # a model with no thinking: no level is kept
    assert load_config(env.toml).llm_active_thinking == "" and "active_thinking" not in [l.split("=")[0].strip() for l in env.toml.read_text(encoding="utf-8").splitlines()]
    back = env.c.put("/api/llm/active", json={"provider": "local", "model": "qwen"}).json()["active"]
    assert back["provider"] == "local" and back["label"] == "qwen" and back["sends_off_pc"] is False and live.llm_model == "qwen" and live.llm_active == "local"


def test_no_model_name_is_accepted_that_the_provider_does_not_list(env):
    env.connect()
    for model in ("gpt-9-typed-by-hand", "", "../../x", "GPT-5.2"):
        res = env.c.put("/api/llm/active", json={"provider": "openai", "model": model})
        assert res.status_code == 422 and "model" in res.json()["errors"], model
    assert env.c.put("/api/llm/active", json={"provider": "local", "model": "not-a-file"}).status_code == 422
    assert env.c.put("/api/llm/active", json={"provider": "openai"}).status_code == 422
    assert env.c.get("/api/llm").json()["active"]["provider"] == "local"                             # nothing was changed


def test_a_thinking_level_must_be_one_the_model_supports(env):
    env.connect()
    assert env.c.put("/api/llm/active", json={"provider": "openai", "model": "gpt-5.2", "thinking": "off"}).status_code == 422
    assert env.c.put("/api/llm/active", json={"provider": "openai", "model": "gpt-4o", "thinking": "high"}).status_code == 422
    assert env.c.put("/api/llm/active", json={"provider": "local", "model": "gemma", "thinking": "high"}).status_code == 422
    assert env.c.put("/api/llm/active", json={"provider": "openai", "model": "gpt-5.2", "thinking": "xhigh"}).status_code == 200


def test_only_a_connected_provider_can_be_chosen(env):
    res = env.c.put("/api/llm/active", json={"provider": "openai", "model": "gpt-5.2"})
    assert res.status_code == 409 and "not connected" in res.json()["detail"]
    assert env.c.put("/api/llm/active", json={"provider": "nope", "model": "x"}).status_code == 409
    assert not env.router.sent("https://api.openai.com")


def test_the_model_is_not_switched_while_planning_runs(env, monkeypatch):
    env.connect()
    monkeypatch.setattr(GpuLease, "active", property(lambda self: True))
    res = env.c.put("/api/llm/active", json={"provider": "openai", "model": "gpt-5.2"})
    assert res.status_code == 409 and "running" in res.json()["detail"]
    assert env.c.put("/api/llm/active", json={"provider": "local", "model": "gemma"}).status_code == 200       # staying where it is is fine


# ---------- sign-in routes ----------

def callback(port: int, path: str, params: dict):
    with httpx.Client(trust_env=False) as c:
        return c.get(f"http://127.0.0.1:{port}{path}", params=params)


def wait_state(env, provider, states):
    for _ in range(300):
        status = env.c.get(f"/api/llm/login/{provider}").json()
        if status["state"] in states:
            return status
        time.sleep(0.02)
    raise AssertionError(status)


def sign_in_chatgpt(env):
    started = env.c.post("/api/llm/login/chatgpt").json()
    q = {k: v[0] for k, v in parse_qs(urlsplit(started["authorize_url"]).query).items()}
    env.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token", {
        "access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 3600, "scope": "openid chatgpt.tokens.use.direct",
        "id_token": jwt({"iss": "https://auth.openai.com", "aud": "issued-1", "exp": time.time() + 3600, "nonce": q["nonce"], "email": "me@example.com"})})
    assert callback(started["port"], "/auth/callback", {"code": "abc", "state": q["state"], "client_id": "issued-1"}).status_code == 200
    return started, wait_state(env, "chatgpt", {"done", "error"})


def test_sign_in_with_chatgpt_then_connect_it_and_disconnect(env):
    assert env.c.post("/api/llm/connections", json={"vendor": "openai", "method": "login"}).status_code == 409           # not signed in yet
    assert env.c.get("/api/llm/login/chatgpt").json()["state"] == "idle"
    started, done = sign_in_chatgpt(env)
    assert started["state"] == "waiting" and started["opened_browser"] and env.opened == [started["authorize_url"]]
    assert done["state"] == "done" and done["signed_in"] and done["email"] == "me@example.com"
    row = env.c.post("/api/llm/connections", json={"vendor": "openai", "method": "login"}).json()
    assert row["connection"]["method"] == "login" and row["detail"] == "Signed in as me@example.com" and row["connection"]["ready"]
    assert env.router.sent("https://api.openai.com/v1/models")[-1].headers["authorization"] == f"Bearer {ACCESS}"       # the sign-in's list is asked for
    said = env.everything_said() + env.toml.read_text(encoding="utf-8")
    assert ACCESS not in said and REFRESH not in said and "issued" not in said
    assert REFRESH not in (env.store.folder / "login-chatgpt.bin").read_text("latin-1")
    models = {g["id"]: g for g in env.c.get("/api/llm/models").json()["groups"]}["openai"]
    assert models["models"] and models["message"]                                                    # no list of its own: the known names, and it says so
    env.router.add("POST", "https://auth.openai.com/api/accounts/oauth/revoke", httpx.Response(200))
    out = env.c.delete("/api/llm/connections/openai").json()
    assert out["connected"] is False and not env.store.exists("login-chatgpt") and env.router.sent("https://auth.openai.com/api/accounts/oauth/revoke")


def test_the_chatgpt_sign_in_lists_models_with_their_levels_when_the_service_gives_them(env):          # unverified shape: see providers/models.py
    sign_in_chatgpt(env)
    env.router.routes.insert(0, ("GET", "https://api.openai.com/v1/models", {"models": [
        {"slug": "gpt-5.6-luna", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}], "default_reasoning_level": "low"},
        {"slug": "hidden-one", "visibility": "hide", "supported_reasoning_levels": []}]}))
    env.c.post("/api/llm/connections", json={"vendor": "openai", "method": "login"})
    models = {g["id"]: g for g in env.c.get("/api/llm/models", params={"refresh": "true"}).json()["groups"]}["openai"]["models"]
    assert [m["id"] for m in models] == ["gpt-5.6-luna"] and models[0]["thinking"] == {"levels": ["low", "high"], "default": "low"}
    assert env.router.sent("https://api.openai.com/v1/models")[-1].url.params["client_version"]


def test_cancel_and_paste_routes_and_unknown_providers(env):
    started = env.c.post("/api/llm/login/chatgpt").json()
    state = parse_qs(urlsplit(started["authorize_url"]).query)["state"][0]
    bad = env.c.post("/api/llm/login/chatgpt/paste", json={"text": "http://127.0.0.1/auth/callback?code=x&state=WRONG"})
    assert bad.status_code == 409 and bad.json()["kind"] == "config"
    assert env.c.post("/api/llm/login/chatgpt/cancel").json()["state"] == "cancelled"
    assert env.c.get("/api/llm/login/unknown").status_code == 404
    assert env.c.get("/api/llm/login/chatgpt-codex").status_code == 404 and env.c.post("/api/llm/login/chatgpt-codex").status_code == 404      # not offered in the app
    assert env.c.get("/api/llm/login").status_code == 404 and env.c.post("/api/llm/logout/chatgpt").status_code in (404, 405)
    assert state


def test_a_failed_sign_in_shows_a_message_not_a_token(env):
    started = env.c.post("/api/llm/login/chatgpt").json()
    state = parse_qs(urlsplit(started["authorize_url"]).query)["state"][0]
    env.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token", httpx.Response(400, json={"error": "invalid_request", "error_description": f"bad code {ACCESS}"}))
    callback(started["port"], "/auth/callback", {"code": "abc", "state": state})
    status = wait_state(env, "chatgpt", {"error"})
    assert status["message"] and ACCESS not in json.dumps(status)
