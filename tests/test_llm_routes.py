"""The /api/llm routes: profiles, keys, the active profile, model lists, the test button and the sign-in routes (fake providers only)."""
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import CONFIG_PATH, load_config
from app.gpu import GpuLease
from app.main import create_app
from tests.llm_fakes import Router, chat_answer, fake_store, jwt

EXAMPLE = CONFIG_PATH.with_name("app.example.toml")
KEY = "key-" + "Zx81Pq33LmN0"
ACCESS = "ACCESS-routes-1234567890"
REFRESH = "REFRESH-routes-1234567890"


class Env:
    def __init__(self, client, router, store, opened, toml):
        self.c, self.router, self.store, self.opened, self.toml = client, router, store, opened, toml

    def make(self, **over):
        body = {"name": "OpenCode Go", "provider": "opencode-go", "model": "kimi-k2", **over}
        res = self.c.post("/api/llm/profiles", json=body)
        assert res.status_code == 200, res.text
        return res.json()

    def everything_said(self) -> str:
        return json.dumps(self.c.get("/api/config").json()) + json.dumps(self.c.get("/api/llm/profiles").json()) + json.dumps(self.c.get("/api/llm/login").json())


@pytest.fixture
def env(tmp_path, comfy):
    toml = tmp_path / "app.toml"
    toml.write_bytes(EXAMPLE.read_bytes())
    config = load_config(toml)
    config.data_dir = tmp_path / "data"
    config.embeddings_enabled = False
    router, opened, store = Router(), [], fake_store(tmp_path)
    app = create_app(config, comfy=comfy, start_worker=False, config_path=toml, provider_transport=router.transport(), secret_store=store,
                     browser_opener=lambda url: opened.append(url) or True)
    with TestClient(app) as client:
        yield Env(client, router, store, opened, toml)


def test_the_provider_list_for_the_ui(env):
    rows = {p["id"]: p for p in env.c.get("/api/llm/providers").json()}
    assert set(rows) == {"opencode-go", "opencode-zen", "deepseek", "openrouter", "openai", "gemini", "custom", "chatgpt", "chatgpt-codex", "gemini-login"}
    assert rows["custom"]["needs_base_url"] and rows["chatgpt"]["login"] and rows["openai"]["env_hint"] == "OPENAI_API_KEY" and rows["openai"]["kind"] == "api_key"


def test_local_is_there_and_active_by_default(env):
    data = env.c.get("/api/llm/profiles").json()
    assert data["active"] == "local" and data["sends_off_pc"] is False
    local = data["profiles"][0]
    assert local["id"] == "local" and local["built_in"] and local["active"] and local["kind"] == "local"
    cfg = env.c.get("/api/config").json()
    assert cfg["llm_active"] == "local" and cfg["llm_sends_data_off_pc"] is False and cfg["llm_model"] == "gemma"


def test_create_update_and_delete_a_profile_written_to_app_toml(env):
    made = env.make(thinking="medium", temperature=0.3, api_key_env="OPENCODE_API_KEY")
    assert made["id"] == "opencode-go" and made["kind"] == "api_key" and made["sends_off_pc"] and not made["ready"] and made["thinking_levels"]
    assert "[[llm.profiles]]" in env.toml.read_text(encoding="utf-8") and 'model = "kimi-k2"' in env.toml.read_text(encoding="utf-8")
    assert env.make()["id"] == "opencode-go-2"                                      # the id is made from the name and kept unique
    changed = env.c.put("/api/llm/profiles/opencode-go", json={"model": "glm-5", "thinking": "high"}).json()
    assert changed["model"] == "glm-5" and changed["thinking"] == "high" and changed["temperature"] == 0.3 and changed["key_removed"] is False
    assert 'model = "glm-5"' in env.toml.read_text(encoding="utf-8")
    assert env.c.delete("/api/llm/profiles/opencode-go-2").json() == {"deleted": "opencode-go-2"}
    assert [p["id"] for p in env.c.get("/api/llm/profiles").json()["profiles"]] == ["local", "opencode-go"]
    assert len(load_config(env.toml).llm_profiles) == 1                            # a restart sees the same profiles
    assert env.c.get("/api/llm/profiles/nope/models").status_code == 404


def test_bad_input_is_422_with_the_fields(env):
    res = env.c.post("/api/llm/profiles", json={"name": "", "provider": "nope", "thinking": "max"})
    assert res.status_code == 422 and {"name", "provider", "thinking"} <= set(res.json()["errors"])
    res = env.c.post("/api/llm/profiles", json={"name": "C", "provider": "custom", "base_url": "http://models.example.com/v1"})
    assert res.status_code == 422 and "base_url" in res.json()["errors"]
    env.make()
    assert env.c.put("/api/llm/profiles/opencode-go", json={"id": "other"}).status_code == 422
    assert env.c.put("/api/llm/profiles/local", json={"model": "x"}).status_code == 400
    assert env.c.delete("/api/llm/profiles/local").status_code == 400
    assert env.c.put("/api/config", json={"llm_profiles": []}).status_code == 422


def test_the_key_is_stored_encrypted_and_never_shown(env):
    env.make(provider="openai", name="OpenAI", model="gpt-4o")
    res = env.c.put("/api/llm/profiles/openai/key", json={"api_key": f"  {KEY}  "})
    assert res.status_code == 200 and res.json()["key"]["source"] == "stored" and res.json()["ready"]
    assert KEY not in res.text and KEY not in env.everything_said()
    blob = (env.store.folder / "key-openai.bin").read_bytes()
    assert KEY.encode() not in blob and env.store.load("key-openai") == {"api_key": KEY}
    assert KEY not in env.toml.read_text(encoding="utf-8")
    for bad in ("short", "has space in it 12345", "", None, 5, "line\nbreak12345"):
        assert env.c.put("/api/llm/profiles/openai/key", json={"api_key": bad}).status_code == 422
    assert env.c.delete("/api/llm/profiles/openai/key").json()["key"]["source"] == "none"
    assert not env.store.exists("key-openai")
    assert env.c.put("/api/llm/profiles/local/key", json={"api_key": KEY}).status_code == 400
    assert not (env.store.folder / "key-local.bin").exists()


def test_a_key_comes_from_a_named_environment_variable(env, monkeypatch):
    monkeypatch.setenv("CP_ROUTE_TEST_KEY", KEY)
    made = env.make(provider="openai", name="OpenAI", model="gpt-4o", api_key_env="CP_ROUTE_TEST_KEY")
    assert made["key"] == {"source": "env", "stored": False, "env_var": "CP_ROUTE_TEST_KEY", "env_found": True} and made["ready"]
    assert KEY not in env.everything_said()


def test_changing_the_provider_or_a_custom_address_drops_the_stored_key(env):
    env.make(provider="custom", name="Mine", model="m", base_url="https://one.example.com/v1")
    env.c.put("/api/llm/profiles/mine/key", json={"api_key": KEY})
    same = env.c.put("/api/llm/profiles/mine", json={"model": "m2", "base_url": "https://one.example.com/v1/"}).json()
    assert same["key_removed"] is False and env.store.exists("key-mine")                # same host: the key stays
    moved = env.c.put("/api/llm/profiles/mine", json={"base_url": "https://two.example.com/v1"}).json()
    assert moved["key_removed"] is True and moved["key"]["source"] == "none" and not env.store.exists("key-mine")


def test_deleting_a_profile_removes_its_key_but_not_the_active_one(env):
    env.make(provider="deepseek", name="DS", model="deepseek-chat")
    env.c.put("/api/llm/profiles/ds/key", json={"api_key": KEY})
    env.c.put("/api/llm/active", json={"profile": "ds"})
    assert env.c.delete("/api/llm/profiles/ds").status_code == 409
    env.c.put("/api/llm/active", json={"profile": "local"})
    assert env.c.delete("/api/llm/profiles/ds").status_code == 200 and not env.store.exists("key-ds")


def test_switching_the_active_profile_applies_at_once_and_sets_the_privacy_flag(env):
    env.make(provider="deepseek", name="DS", model="deepseek-chat")
    res = env.c.put("/api/llm/active", json={"profile": "ds"})
    assert res.status_code == 200 and res.json()["active"] == "ds" and res.json()["sends_off_pc"] is True
    st = env.c.app.state
    assert st.config.active_profile.id == "ds" and st.config.llm_label == "DS · deepseek-chat"      # the live config: no restart
    assert 'active = "ds"' in env.toml.read_text(encoding="utf-8")
    cfg = env.c.get("/api/config").json()
    assert cfg["llm_active"] == "ds" and cfg["llm_sends_data_off_pc"] is True
    assert env.c.get("/api/llm/active").json()["profile"]["name"] == "DS"
    back = env.c.put("/api/config", json={"llm_active": "local"}).json()                   # the settings route does the same
    assert back["llm_active"] == "local" and back["llm_sends_data_off_pc"] is False and back["changed"] == ["llm_active"]
    assert env.c.put("/api/llm/active", json={"profile": "nope"}).status_code == 404
    assert env.c.put("/api/config", json={"llm_active": "nope"}).status_code == 422


def test_the_active_profile_is_not_switched_while_planning_runs(env, monkeypatch):
    env.make(provider="deepseek", name="DS", model="deepseek-chat")
    monkeypatch.setattr(GpuLease, "active", property(lambda self: True))
    res = env.c.put("/api/llm/active", json={"profile": "ds"})
    assert res.status_code == 409 and "running" in res.json()["detail"]
    assert env.c.put("/api/config", json={"llm_active": "ds"}).status_code == 409
    assert env.c.put("/api/llm/active", json={"profile": "local"}).status_code == 200       # staying where it is is fine


def test_model_list_and_test_routes(env):
    env.make(provider="openai", name="OpenAI", model="gpt-4o")
    env.c.put("/api/llm/profiles/openai/key", json={"api_key": KEY})
    env.router.add("GET", "https://api.openai.com/v1/models", {"data": [{"id": "gpt-4o"}, {"id": "o3-mini"}]})
    first = env.c.get("/api/llm/profiles/openai/models").json()
    assert [m["id"] for m in first["models"]] == ["gpt-4o", "o3-mini"] and first["source"] == "live" and first["models"][1]["thinking"] == ["low", "medium", "high"]
    assert env.c.get("/api/llm/profiles/openai/models").json()["cached"] is True
    assert env.c.get("/api/llm/profiles/openai/models", params={"refresh": "true"}).json()["cached"] is False
    env.router.add("POST", "https://api.openai.com/v1/chat/completions", chat_answer('{"ok": true}'))
    assert env.c.post("/api/llm/profiles/openai/test").json()["ok"] is True
    env.router.routes.insert(0, ("POST", "https://api.openai.com/", httpx.Response(401, text="nope")))
    out = env.c.post("/api/llm/profiles/openai/test").json()
    assert out["ok"] is False and out["kind"] == "login"
    env.router.routes.insert(0, ("GET", "https://api.openai.com/", httpx.Response(429, text="slow")))
    res = env.c.get("/api/llm/profiles/openai/models", params={"refresh": "true"})
    assert res.status_code == 502 and res.json()["kind"] == "quota"
    local = env.c.post("/api/llm/profiles/local/test").json()
    assert "ok" in local and not env.router.sent("http://127.0.0.1")               # never starts the local model


def test_provider_errors_have_status_codes_and_kinds(env):
    env.make(provider="chatgpt", name="ChatGPT", model="gpt-5.6-luna")
    out = env.c.post("/api/llm/profiles/chatgpt/test").json()
    assert out["ok"] is False and out["kind"] == "login" and "Not signed in" in out["message"]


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


def test_sign_in_with_chatgpt_through_the_routes_and_log_out(env):
    from urllib.parse import parse_qs, urlsplit
    env.make(provider="chatgpt", name="ChatGPT", model="gpt-5.6-luna")
    assert env.c.get("/api/llm/login/chatgpt").json()["state"] == "idle"
    started = env.c.post("/api/llm/login/chatgpt").json()
    assert started["state"] == "waiting" and started["opened_browser"] and env.opened == [started["authorize_url"]]
    q = {k: v[0] for k, v in parse_qs(urlsplit(started["authorize_url"]).query).items()}
    env.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token", {
        "access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 3600, "scope": "openid chatgpt.tokens.use.direct",
        "id_token": jwt({"iss": "https://auth.openai.com", "aud": "issued-1", "exp": time.time() + 3600, "nonce": q["nonce"], "email": "me@example.com"})})
    assert callback(started["port"], "/auth/callback", {"code": "abc", "state": q["state"], "client_id": "issued-1"}).status_code == 200
    done = wait_state(env, "chatgpt", {"done", "error"})
    assert done["state"] == "done" and done["signed_in"] and done["email"] == "me@example.com"
    profile = env.c.get("/api/llm/profiles").json()["profiles"][1]
    assert profile["login"]["signed_in"] and profile["ready"] and profile["problem"] == ""
    said = env.everything_said()
    assert ACCESS not in said and REFRESH not in said and "issued" not in env.toml.read_text(encoding="utf-8")
    assert ACCESS not in env.toml.read_text(encoding="utf-8") and REFRESH not in (env.store.folder / "login-chatgpt.bin").read_text("latin-1")
    env.router.add("POST", "https://auth.openai.com/api/accounts/oauth/revoke", httpx.Response(200))
    out = env.c.post("/api/llm/logout/chatgpt").json()
    assert out["signed_in"] is False and not env.store.exists("login-chatgpt") and env.router.sent("https://auth.openai.com/api/accounts/oauth/revoke")


def test_cancel_and_paste_routes_and_unknown_providers(env):
    started = env.c.post("/api/llm/login/chatgpt-codex").json()
    from urllib.parse import parse_qs, urlsplit
    state = parse_qs(urlsplit(started["authorize_url"]).query)["state"][0]
    assert started["state"] == "waiting" and "localhost" in parse_qs(urlsplit(started["authorize_url"]).query)["redirect_uri"][0]
    bad = env.c.post("/api/llm/login/chatgpt-codex/paste", json={"text": "http://localhost:1455/auth/callback?code=x&state=WRONG"})
    assert bad.status_code == 409 and bad.json()["kind"] == "config"
    env.router.add("POST", "https://auth.openai.com/oauth/token", {"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 3600})
    ok = env.c.post("/api/llm/login/chatgpt-codex/paste", json={"text": f"http://localhost:1455/auth/callback?code=pasted&state={state}"})
    assert ok.status_code == 200
    assert wait_state(env, "chatgpt-codex", {"done", "error"})["state"] == "done"
    env.c.post("/api/llm/login/chatgpt")
    assert env.c.post("/api/llm/login/chatgpt/cancel").json()["state"] == "cancelled"
    assert env.c.get("/api/llm/login/unknown").status_code == 404 and env.c.post("/api/llm/logout/local").status_code == 404
    overview = env.c.get("/api/llm/login").json()
    assert set(overview) == {"chatgpt", "chatgpt-codex", "gemini-login"} and ACCESS not in json.dumps(overview)


def test_a_failed_sign_in_shows_a_message_not_a_token(env):
    from urllib.parse import parse_qs, urlsplit
    started = env.c.post("/api/llm/login/chatgpt").json()
    state = parse_qs(urlsplit(started["authorize_url"]).query)["state"][0]
    env.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token", httpx.Response(400, json={"error": "invalid_request", "error_description": f"bad code {ACCESS}"}))
    callback(started["port"], "/auth/callback", {"code": "abc", "state": state})
    status = wait_state(env, "chatgpt", {"error"})
    assert status["message"] and ACCESS not in json.dumps(status)
