"""Subscription logins with fake HTTP: authorize URLs, loopback listener, state / PKCE / nonce checks, token exchange, refresh, logout."""
import asyncio
import hashlib
import json
import socket
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.llm.auth import chatgpt, google
from app.llm.auth.oauth import Credentials, b64url
from app.llm.errors import LlmError
from app.llm.runtime import LlmRuntime
from tests.llm_fakes import Router, fake_store, form, jwt

ACCESS, REFRESH = "ACCESS-tok-1234567890", "REFRESH-tok-1234567890"


@pytest.fixture
async def rt(tmp_path, config, monkeypatch):
    router = Router()
    opened = []
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
    runtime = LlmRuntime(config, router.transport(), fake_store(tmp_path), opener=lambda url: opened.append(url) or True, sleep=sleep)
    runtime.router, runtime.opened, runtime.slept = router, opened, slept
    # never bind the providers' fixed ports in tests: something real (a Codex or Gemini CLI login) may be using them
    monkeypatch.setattr(chatgpt.CodexFlow, "ports", (0,))
    monkeypatch.setattr(google.GeminiFlow, "ports", (0,))
    yield runtime
    await runtime.close()


def query(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


async def visit(port: int, path: str, params: dict, host: str | None = None) -> httpx.Response:
    async with httpx.AsyncClient(trust_env=False) as c:
        return await c.get(f"http://127.0.0.1:{port}{path}", params=params, headers={"Host": host} if host else None)


async def wait_for(rt, provider, states, tries=300):
    for _ in range(tries):
        status = rt.logins.status(provider)
        if status["state"] in states:
            return status
        await asyncio.sleep(0.01)
    raise AssertionError(f"still {rt.logins.status(provider)['state']}")


def id_token(**claims):
    base = {"iss": "https://auth.openai.com", "aud": "issued-client-1", "exp": time.time() + 3600, "email": "me@example.com"}
    return jwt({**base, **claims})


def chatgpt_token_answer(nonce: str, **over):
    answer = {"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 3600, "scope": "openid email chatgpt.tokens.use.direct",
              "id_token": id_token(nonce=nonce)}
    return {**answer, **over}


# ---------- ChatGPT, current ----------

async def test_chatgpt_sign_in_end_to_end(rt):
    rt.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token", lambda r: chatgpt_token_answer(nonce))
    status = await rt.logins.start("chatgpt")
    assert status["state"] == "waiting" and rt.opened == [status["authorize_url"]]
    url = status["authorize_url"]
    q = query(url)
    nonce = q["nonce"]
    assert urlsplit(url).netloc == "auth.openai.com" and urlsplit(url).path == "/api/accounts/authorize"
    assert q["client_id"] == "dynamic_agent_client" and q["response_type"] == "code" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == f"http://127.0.0.1:{status['port']}/auth/callback" and q["resource"] == "https://api.openai.com/v1"
    assert "chatgpt.tokens.use.direct" in q["scope"].split() and "offline_access" in q["scope"].split() and q["ext_agent_host_id"].startswith("urn:uuid:")
    assert len(q["state"]) >= 40 and len(nonce) >= 40
    # the listener is on this PC only
    assert rt.logins._listeners["chatgpt"]._server.sockets[0].getsockname()[0] == "127.0.0.1"
    # a request with the wrong state, the wrong path, or another Host name is ignored; the wait goes on
    assert (await visit(status["port"], "/auth/callback", {"code": "c1", "state": "WRONG"})).status_code == 400
    assert (await visit(status["port"], "/other", {"code": "c1", "state": q["state"]})).status_code == 404
    assert (await visit(status["port"], "/auth/callback", {"code": "c1", "state": q["state"]}, host="evil.example")).status_code == 404
    assert rt.logins.status("chatgpt")["state"] == "waiting" and not rt.router.calls
    # the real redirect
    assert (await visit(status["port"], "/auth/callback", {"code": "code-abc", "state": q["state"], "client_id": "issued-client-1"})).status_code == 200
    done = await wait_for(rt, "chatgpt", {"done", "error"})
    assert done["state"] == "done" and done["signed_in"] and done["email"] == "me@example.com"
    sent = form(rt.router.calls[0])
    assert sent["grant_type"] == "authorization_code" and sent["code"] == "code-abc" and sent["client_id"] == "issued-client-1"
    assert sent["redirect_uri"] == q["redirect_uri"] and sent["resource"] == "https://api.openai.com/v1"
    assert b64url(hashlib.sha256(sent["code_verifier"].encode()).digest()) == q["code_challenge"]            # PKCE
    stored = rt.store.load("login-chatgpt")
    assert stored["access"] == ACCESS and stored["refresh"] == REFRESH and stored["client_id"] == "issued-client-1"
    for blob in (rt.store.folder / "login-chatgpt.bin", rt.store.folder / "chatgpt-host.bin"):
        assert ACCESS.encode() not in blob.read_bytes() and REFRESH.encode() not in blob.read_bytes()
    assert ACCESS not in str(done) and REFRESH not in str(done)
    # the next sign-in reuses the issued client and the same host id
    again = await rt.logins.start("chatgpt")
    assert query(again["authorize_url"])["client_id"] == "issued-client-1" and query(again["authorize_url"])["ext_agent_host_id"] == q["ext_agent_host_id"]


@pytest.mark.parametrize("change", [{"nonce": "other-nonce"}, {"iss": "https://evil.example"}, {"aud": "someone-else"}, {"exp": 1}])
async def test_chatgpt_id_token_must_check_out(rt, change):
    status = await rt.logins.start("chatgpt")
    q = query(status["authorize_url"])
    rt.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token",
                  lambda r: chatgpt_token_answer("x", id_token=id_token(**{"nonce": q["nonce"], **change})))
    await visit(status["port"], "/auth/callback", {"code": "c", "state": q["state"], "client_id": "issued-client-1"})
    done = await wait_for(rt, "chatgpt", {"done", "error"})
    assert done["state"] == "error" and not done["signed_in"] and not rt.store.exists("login-chatgpt")


@pytest.mark.parametrize("answer", [{"scope": "openid email"}, {"refresh_token": ""}, {"id_token": ""}])
async def test_chatgpt_requires_the_sharing_scope_a_refresh_token_and_an_id_token(rt, answer):
    status = await rt.logins.start("chatgpt")
    q = query(status["authorize_url"])
    rt.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token", lambda r: chatgpt_token_answer(q["nonce"], **answer))
    await visit(status["port"], "/auth/callback", {"code": "c", "state": q["state"], "client_id": "issued-client-1"})
    assert (await wait_for(rt, "chatgpt", {"done", "error"}))["state"] == "error" and not rt.store.exists("login-chatgpt")


async def test_a_denied_sign_in_is_reported(rt):
    status = await rt.logins.start("chatgpt")
    q = query(status["authorize_url"])
    await visit(status["port"], "/auth/callback", {"error": "access_denied", "error_description": "The user said no", "state": q["state"]})
    done = await wait_for(rt, "chatgpt", {"error"})
    assert "said no" in done["message"]


# ---------- ChatGPT, Codex ----------

async def test_codex_sign_in_uses_the_legacy_client_and_reads_the_account_id(rt):
    status = await rt.logins.start("chatgpt-codex")
    q = query(status["authorize_url"])
    assert urlsplit(status["authorize_url"]).path == "/oauth/authorize" and q["client_id"] == "app_EMoamEEZ73f0CkXaXp7hrann"
    assert q["redirect_uri"] == f"http://localhost:{status['port']}/auth/callback" and q["codex_cli_simplified_flow"] == "true" and "nonce" not in q
    rt.router.add("POST", "https://auth.openai.com/oauth/token", {"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 3600,
                                                                   "id_token": jwt({"https://api.openai.com/auth": {"chatgpt_account_id": "acct-77"}, "email": "c@example.com"})})
    await visit(status["port"], "/auth/callback", {"code": "cc", "state": q["state"]})
    assert (await wait_for(rt, "chatgpt-codex", {"done", "error"}))["state"] == "done"
    sent = form(rt.router.calls[0])
    assert sent["client_id"] == "app_EMoamEEZ73f0CkXaXp7hrann" and sent["grant_type"] == "authorization_code"
    stored = rt.store.load("login-chatgpt-codex")
    assert stored["account_id"] == "acct-77" and stored["email"] == "c@example.com"


def test_the_providers_fixed_ports_and_hosts():
    """Read straight from the source files, because the fixture above replaces the ports so no test binds them."""
    import inspect
    assert "ports = (1455, 1457)" in inspect.getsource(chatgpt.CodexFlow) and 'redirect_host = "localhost"' in inspect.getsource(chatgpt.CodexFlow)
    assert "ports = (8085,)" in inspect.getsource(google.GeminiFlow) and 'redirect_host = "localhost"' in inspect.getsource(google.GeminiFlow)
    assert 'redirect_host = "127.0.0.1"' in inspect.getsource(chatgpt.ChatGptFlow) and "ports = (0,)" in inspect.getsource(chatgpt.ChatGptFlow)


async def test_a_busy_port_is_a_clear_error_and_the_second_port_is_tried(rt, monkeypatch):
    def free_port():
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]
    first, second = free_port(), free_port()
    monkeypatch.setattr(chatgpt.CodexFlow, "ports", (first, second))
    with socket.socket() as busy1:
        busy1.bind(("127.0.0.1", first))
        busy1.listen()
        started = await rt.logins.start("chatgpt-codex")
        assert started["port"] == second                                   # the fallback port
        with socket.socket() as busy2:
            busy2.bind(("127.0.0.1", free_port()))
            monkeypatch.setattr(chatgpt.CodexFlow, "ports", (first, busy2.getsockname()[1]))
            busy2.listen()
            with pytest.raises(LlmError) as e:
                await rt.logins.start("chatgpt-codex")
            assert e.value.kind == "config" and "port" in e.value.message and str(first) in e.value.message


# ---------- Gemini ----------

async def test_gemini_sign_in_and_onboarding(rt, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    status = await rt.logins.start("gemini-login")
    q = query(status["authorize_url"])
    assert urlsplit(status["authorize_url"]).netloc == "accounts.google.com"
    assert q["client_id"] == google.CLIENT_ID and q["access_type"] == "offline" and q["prompt"] == "consent" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == f"http://localhost:{status['port']}/oauth2callback" and "cloud-platform" in q["scope"]
    r = rt.router
    r.add("POST", "https://oauth2.googleapis.com/token", {"access_token": "ya29.GOOGLE-access-1234567890", "refresh_token": "1//GOOGLE-refresh-1234567890", "expires_in": 3599, "scope": "a b"})
    r.add("GET", "https://www.googleapis.com/oauth2/v1/userinfo", {"email": "g@example.com"})
    r.add("POST", "https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist", {"allowedTiers": [{"id": "legacy-tier"}, {"id": "free-tier", "isDefault": True}]})
    r.add("POST", "https://cloudcode-pa.googleapis.com/v1internal:onboardUser", {"name": "operations/op-1", "done": False})
    polls = []

    def poll(request):
        polls.append(1)
        return {"name": "operations/op-1", "done": len(polls) > 1, "response": {"cloudaicompanionProject": {"id": "proj-777"}}}
    r.add("GET", "https://cloudcode-pa.googleapis.com/v1internal/operations/op-1", poll)
    await visit(status["port"], "/oauth2callback", {"code": "gc", "state": q["state"]})
    done = await wait_for(rt, "gemini-login", {"done", "error"})
    assert done["state"] == "done" and done["email"] == "g@example.com"
    token_form = form(r.sent("https://oauth2.googleapis.com/token")[0])
    assert token_form["client_secret"] == google.CLIENT_SECRET and token_form["code"] == "gc" and token_form["grant_type"] == "authorization_code"
    assert b64url(hashlib.sha256(token_form["code_verifier"].encode()).digest()) == q["code_challenge"]
    assert r.sent("https://www.googleapis.com/")[0].headers["authorization"] == "Bearer ya29.GOOGLE-access-1234567890"
    onboard = r.sent("https://cloudcode-pa.googleapis.com/v1internal:onboardUser")[0]
    assert json.loads(onboard.content)["tierId"] == "free-tier" and len(polls) == 2 and rt.slept == [5, 5]
    stored = rt.store.load("login-gemini-login")
    assert stored["project_id"] == "proj-777" and stored["refresh"].startswith("1//GOOGLE")


async def test_gemini_account_that_already_has_a_tier_skips_onboarding(rt, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    status = await rt.logins.start("gemini-login")
    q = query(status["authorize_url"])
    r = rt.router
    r.add("POST", "https://oauth2.googleapis.com/token", {"access_token": "ya29.AAAAAAAAAAAAAAAAAAAAAAA", "refresh_token": "1//BBBBBBBBBBBBBBBBBBBBBBBB", "expires_in": 3599})
    r.add("GET", "https://www.googleapis.com/", {"email": "g@example.com"})
    r.add("POST", "https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist", {"currentTier": {"id": "standard-tier"}, "cloudaicompanionProject": "existing-proj"})
    await visit(status["port"], "/oauth2callback", {"code": "gc", "state": q["state"]})
    assert (await wait_for(rt, "gemini-login", {"done", "error"}))["state"] == "done"
    assert rt.store.load("login-gemini-login")["project_id"] == "existing-proj" and not r.sent("https://cloudcode-pa.googleapis.com/v1internal:onboardUser")


async def test_gemini_needs_a_refresh_token_and_a_project_for_paid_tiers(rt, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    r = rt.router
    status = await rt.logins.start("gemini-login")
    r.add("POST", "https://oauth2.googleapis.com/token", {"access_token": "ya29.AAAAAAAAAAAAAAAAAAAAAAA", "expires_in": 3599})
    await visit(status["port"], "/oauth2callback", {"code": "gc", "state": query(status["authorize_url"])["state"]})
    assert "refresh token" in (await wait_for(rt, "gemini-login", {"error"}))["message"]
    r.routes.clear()
    status = await rt.logins.start("gemini-login")
    r.add("POST", "https://oauth2.googleapis.com/token", {"access_token": "ya29.AAAAAAAAAAAAAAAAAAAAAAA", "refresh_token": "1//BBBBBBBBBBBBBBBBBBBBBBBB", "expires_in": 3599})
    r.add("GET", "https://www.googleapis.com/", {"email": "g@example.com"})
    r.add("POST", "https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist", {"allowedTiers": [{"id": "standard-tier", "isDefault": True}]})
    await visit(status["port"], "/oauth2callback", {"code": "gc", "state": query(status["authorize_url"])["state"]})
    done = await wait_for(rt, "gemini-login", {"error"})
    assert "GOOGLE_CLOUD_PROJECT" in done["message"] and not rt.store.exists("login-gemini-login")


# ---------- paste, cancel, time out ----------

async def test_a_pasted_redirect_or_code_completes_the_sign_in(rt):
    rt.router.add("POST", "https://auth.openai.com/oauth/token", {"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 3600})
    status = await rt.logins.start("chatgpt-codex")
    q = query(status["authorize_url"])
    with pytest.raises(LlmError):
        rt.logins.paste("chatgpt-codex", "http://localhost:1455/auth/callback?code=c1&state=WRONG")
    with pytest.raises(LlmError):
        rt.logins.paste("chatgpt-codex", "http://localhost:1455/auth/callback?code=c1")          # no state at all
    with pytest.raises(LlmError):
        rt.logins.paste("chatgpt-codex", "  ")
    assert rt.logins.status("chatgpt-codex")["state"] == "waiting"
    rt.logins.paste("chatgpt-codex", f"http://localhost:1455/auth/callback?code=pasted-code&state={q['state']}")
    assert (await wait_for(rt, "chatgpt-codex", {"done", "error"}))["state"] == "done"
    assert form(rt.router.calls[0])["code"] == "pasted-code"
    with pytest.raises(LlmError):
        rt.logins.paste("chatgpt-codex", "late")                                                  # nothing is waiting any more
    # a bare code works too
    status = await rt.logins.start("chatgpt-codex")
    rt.logins.paste("chatgpt-codex", "bare-code-1")
    await wait_for(rt, "chatgpt-codex", {"done", "error"})
    assert form(rt.router.calls[-1])["code"] == "bare-code-1"


async def test_cancel_closes_the_listener(rt):
    status = await rt.logins.start("chatgpt")
    port = status["port"]
    assert (await rt.logins.cancel("chatgpt"))["state"] == "cancelled"
    with pytest.raises(httpx.ConnectError):
        await visit(port, "/auth/callback", {})
    assert not rt.store.exists("login-chatgpt")


async def test_starting_again_replaces_the_waiting_sign_in(rt):
    first = await rt.logins.start("chatgpt")
    second = await rt.logins.start("chatgpt")
    assert first["authorize_url"] != second["authorize_url"]
    assert query(first["authorize_url"])["state"] != query(second["authorize_url"])["state"]
    # the first one's state no longer works
    assert (await visit(second["port"], "/auth/callback", {"code": "c", "state": query(first["authorize_url"])["state"]})).status_code == 400


async def test_the_sign_in_times_out(rt):
    rt.logins.timeout = 0.15
    status = await rt.logins.start("chatgpt")
    done = await wait_for(rt, "chatgpt", {"timeout"})
    assert done["state"] == "timeout" and "wasn't finished" in done["message"]
    with pytest.raises(httpx.ConnectError):
        await visit(status["port"], "/auth/callback", {})


async def test_the_browser_is_only_opened_on_the_providers_sign_in_host(rt, monkeypatch):
    monkeypatch.setattr(chatgpt.ChatGptFlow, "authorize", "https://evil.example/authorize")
    with pytest.raises(LlmError):
        await rt.logins.start("chatgpt")
    assert rt.opened == []


# ---------- tokens: refresh ----------

def put(rt, provider, access="OLD-access-1234567890", expires_in=3600, **kw):
    rt.store.save(f"login-{provider}", Credentials(access, REFRESH, time.time() + expires_in, client_id="issued-client-1", **kw).to_dict())


async def test_refresh_is_single_flight_and_keeps_the_rotated_token(rt):
    put(rt, "chatgpt", expires_in=60)
    calls = []

    def refresh(request):
        calls.append(form(request))
        return {"access_token": "NEW-access-1234567890", "refresh_token": "ROTATED-refresh-1234567890", "expires_in": 3600}
    rt.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token", refresh)
    results = await asyncio.gather(*(rt.logins.credentials("chatgpt") for _ in range(6)))
    assert len(calls) == 1 and all(c.access == "NEW-access-1234567890" for c in results)
    assert calls[0]["grant_type"] == "refresh_token" and calls[0]["refresh_token"] == REFRESH and calls[0]["client_id"] == "issued-client-1"
    assert rt.store.load("login-chatgpt")["refresh"] == "ROTATED-refresh-1234567890"


async def test_refresh_happens_five_minutes_before_expiry(rt):
    rt.router.add("POST", "https://auth.openai.com/api/accounts/oauth/token", {"access_token": "NEW-access-1234567890", "expires_in": 3600})
    put(rt, "chatgpt", expires_in=360)                      # 6 minutes left: fine
    assert (await rt.logins.credentials("chatgpt")).access == "OLD-access-1234567890" and not rt.router.calls
    put(rt, "chatgpt", expires_in=240)                      # 4 minutes left: refreshed
    assert (await rt.logins.credentials("chatgpt")).access == "NEW-access-1234567890" and len(rt.router.calls) == 1
    assert rt.store.load("login-chatgpt")["refresh"] == REFRESH           # no new refresh token came: the old one is kept


@pytest.mark.parametrize("provider,url", [("chatgpt", "https://auth.openai.com/api/accounts/oauth/token"), ("chatgpt-codex", "https://auth.openai.com/oauth/token"),
                                          ("gemini-login", "https://oauth2.googleapis.com/token")])
async def test_invalid_grant_means_sign_in_again(rt, provider, url):
    put(rt, provider, expires_in=10)
    rt.router.add("POST", url, httpx.Response(400, json={"error": "invalid_grant", "error_description": "Token has been expired or revoked."}))
    with pytest.raises(LlmError) as e:
        await rt.logins.credentials(provider)
    assert e.value.kind == "login" and "Sign in again" in e.value.message
    assert not rt.store.exists(f"login-{provider}")
    account = rt.logins.account(provider)
    assert not account["signed_in"] and account["needs_login"]
    with pytest.raises(LlmError):
        await rt.logins.credentials(provider)                  # and it doesn't keep calling the provider
    assert len(rt.router.calls) == 1


async def test_not_signed_in(rt):
    with pytest.raises(LlmError) as e:
        await rt.logins.credentials("chatgpt")
    assert e.value.kind == "login" and "Not signed in" in e.value.message


# ---------- logout ----------

async def test_logout_revokes_best_effort_and_deletes(rt):
    put(rt, "chatgpt")
    rt.router.add("POST", "https://auth.openai.com/api/accounts/oauth/revoke", httpx.Response(200))
    status = await rt.logins.logout("chatgpt")
    sent = form(rt.router.calls[0])
    assert sent["token"] == REFRESH and sent["token_type_hint"] == "refresh_token" and sent["client_id"] == "issued-client-1"
    assert not status["signed_in"] and not rt.store.exists("login-chatgpt")


async def test_logout_works_when_the_provider_cannot_be_reached(rt):
    put(rt, "gemini-login")

    def down(request):
        raise httpx.ConnectError("offline")
    rt.router.add("POST", "https://oauth2.googleapis.com/revoke", down)
    assert not (await rt.logins.logout("gemini-login"))["signed_in"] and not rt.store.exists("login-gemini-login")
    put(rt, "chatgpt-codex")
    assert not (await rt.logins.logout("chatgpt-codex"))["signed_in"]          # the older login has no revoke address: just deleted
