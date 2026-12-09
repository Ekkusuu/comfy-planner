"""ChatGPT subscription logins: "Sign in with ChatGPT" (current) and the older Codex login.

Current (research section 1.2): authorize at auth.openai.com/api/accounts/authorize with the dynamic agent client, a loopback redirect on
127.0.0.1 and any free port, scopes that include chatgpt.tokens.use.direct, resource https://api.openai.com/v1, PKCE, state and nonce.
The first sign-in registers a client of its own: OpenAI returns its client_id on the redirect and it is kept (encrypted) for the next one.
The ID token is checked for issuer, audience, expiry and nonce. Its signature is not: it comes straight from OpenAI's token endpoint
over TLS (checked against the host allowlist), which OpenID Connect allows (Core 3.1.3.7, point 6).

Older Codex login (section 1.1): client app_EMoamEEZ73f0CkXaXp7hrann, redirect http://localhost:1455/auth/callback (1457 when 1455 is busy).
The Codex backend wants the ChatGPT account id from the token as a header.
"""
import time
import uuid
from urllib.parse import quote, urlencode

from app.llm.auth.oauth import (REVOKE_TIMEOUT, TOKEN_TIMEOUT, Credentials, LoginExpired, LoginSession, jwt_claims, oauth_error)
from app.llm.errors import LlmError, http_error

ISSUER = "https://auth.openai.com"
AUTH_HOSTS = frozenset({"auth.openai.com"})
RESOURCE = "https://api.openai.com/v1"
SHARING_SCOPE = "chatgpt.tokens.use.direct"
REGISTRATION_CLIENT = "dynamic_agent_client"
AGENT_NAME = "Comfy Planner"
HOST_BLOB = "chatgpt-host"            # the client id OpenAI issued and this install's agent host id: not secret, but kept in the same encrypted store
LEGACY_CLIENT = "app_EMoamEEZ73f0CkXaXp7hrann"


async def _token_request(http, url: str, form: dict, label: str):
    resp = await http.send("POST", url, hosts=AUTH_HOSTS, label=label, data=form, headers={"Accept": "application/json"}, timeout=TOKEN_TIMEOUT)
    if resp.status_code >= 400:
        if oauth_error(resp) == "invalid_grant":
            raise LoginExpired()
        raise http_error(label, resp.status_code, resp.text, signed_in=True)
    try:
        return resp.json()
    except ValueError:
        raise LlmError("server", f"{label} sent an answer the app can't read.") from None


class ChatGptFlow:
    """Sign in with ChatGPT (current)."""
    id = "chatgpt"
    label = "ChatGPT"
    auth_host = "auth.openai.com"
    redirect_host = "127.0.0.1"
    ports = (0,)
    path = "/auth/callback"
    authorize = f"{ISSUER}/api/accounts/authorize"
    token = f"{ISSUER}/api/accounts/oauth/token"
    revoke_url = f"{ISSUER}/api/accounts/oauth/revoke"
    scope = f"openid profile email offline_access resource.invoke {SHARING_SCOPE}"

    def __init__(self, store, clock=time.time):
        self.store, self.clock = store, clock

    def _host(self) -> dict:
        try:
            return self.store.load(HOST_BLOB) or {}
        except Exception:
            return {}

    def authorize_url(self, s: LoginSession) -> str:
        host = self._host()
        s.extra = {"client_id": host.get("client_id") or REGISTRATION_CLIENT, "host_id": host.get("host_id") or f"urn:uuid:{uuid.uuid4()}"}
        return self.authorize + "?" + urlencode({
            "client_id": s.extra["client_id"], "agent_name_hint": AGENT_NAME, "ext_agent_host_id": s.extra["host_id"], "response_type": "code",
            "redirect_uri": s.redirect_uri, "scope": self.scope, "resource": RESOURCE, "state": s.state, "nonce": s.nonce,
            "code_challenge_method": "S256", "code_challenge": s.challenge}, safe=":/", quote_via=quote)

    async def exchange(self, http, s: LoginSession, params: dict) -> Credentials:
        client_id = params.get("client_id") or s.extra["client_id"]      # the client OpenAI issued for this install, when it says so
        data = await _token_request(http, self.token, {
            "grant_type": "authorization_code", "client_id": client_id, "code": params["code"], "code_verifier": s.verifier,
            "redirect_uri": s.redirect_uri, "resource": RESOURCE}, "ChatGPT sign-in")
        scopes = str(data.get("scope", "")).split()
        if SHARING_SCOPE not in scopes or not data.get("id_token") or not data.get("access_token") or not data.get("refresh_token"):
            raise LlmError("login", "ChatGPT didn't grant the access this app needs (the token-sharing scope, an ID token or a refresh token). Try signing in again.")
        claims = self._check_id_token(data["id_token"], client_id, s.nonce)
        self.store.save(HOST_BLOB, {"client_id": client_id, "host_id": s.extra["host_id"]})
        return Credentials(data["access_token"], data["refresh_token"], self.clock() + float(data.get("expires_in") or 3600),
                           client_id, scopes, str(claims.get("email", "")))

    def _check_id_token(self, token: str, client_id: str, nonce: str) -> dict:
        claims = jwt_claims(token)
        aud = claims.get("aud")
        if (claims.get("iss") != ISSUER or client_id not in ([aud] if isinstance(aud, str) else aud or []) or float(claims.get("exp") or 0) < self.clock() - 60
                or claims.get("nonce") != nonce):
            raise LlmError("login", "ChatGPT's sign-in answer didn't check out (issuer, audience, expiry or nonce), so it was not used. Try again.")
        return claims

    async def refresh(self, http, c: Credentials) -> Credentials:
        data = await _token_request(http, self.token, {"grant_type": "refresh_token", "client_id": c.client_id, "refresh_token": c.refresh,
                                                       "resource": RESOURCE}, "ChatGPT sign-in")
        return Credentials(data["access_token"], data.get("refresh_token") or c.refresh, self.clock() + float(data.get("expires_in") or 3600),
                           c.client_id, c.scopes, c.email, c.account_id)

    async def revoke(self, http, c: Credentials) -> None:
        await http.send("POST", self.revoke_url, hosts=AUTH_HOSTS, label="ChatGPT sign-in", timeout=REVOKE_TIMEOUT,
                        data={"token": c.refresh, "token_type_hint": "refresh_token", "client_id": c.client_id})

    async def finish(self, http, c: Credentials) -> Credentials:
        return c


class CodexFlow:
    """The older Codex login (browser)."""
    id = "chatgpt-codex"
    label = "ChatGPT (Codex)"
    auth_host = "auth.openai.com"
    redirect_host = "localhost"
    ports = (1455, 1457)
    path = "/auth/callback"
    authorize = f"{ISSUER}/oauth/authorize"
    token = f"{ISSUER}/oauth/token"
    scope = "openid profile email offline_access"

    def __init__(self, clock=time.time):
        self.clock = clock

    def authorize_url(self, s: LoginSession) -> str:
        return self.authorize + "?" + urlencode({
            "response_type": "code", "client_id": LEGACY_CLIENT, "redirect_uri": s.redirect_uri, "scope": self.scope,
            "code_challenge": s.challenge, "code_challenge_method": "S256", "id_token_add_organizations": "true",
            "codex_cli_simplified_flow": "true", "state": s.state, "originator": "comfy_planner"}, safe=":/", quote_via=quote)

    async def exchange(self, http, s: LoginSession, params: dict) -> Credentials:
        data = await _token_request(http, self.token, {
            "grant_type": "authorization_code", "code": params["code"], "redirect_uri": s.redirect_uri, "client_id": LEGACY_CLIENT,
            "code_verifier": s.verifier}, "ChatGPT sign-in")
        if not data.get("access_token") or not data.get("refresh_token"):
            raise LlmError("login", "ChatGPT didn't return a refresh token. Try signing in again.")
        return self._credentials(data, data["refresh_token"], "")

    def _credentials(self, data: dict, refresh: str, email: str) -> Credentials:
        claims = jwt_claims(data.get("id_token") or "") or jwt_claims(data["access_token"])
        auth = claims.get("https://api.openai.com/auth") or {}
        orgs = claims.get("organizations") or []
        account = claims.get("chatgpt_account_id") or auth.get("chatgpt_account_id") or (orgs[0].get("id") if orgs and isinstance(orgs[0], dict) else "")
        return Credentials(data["access_token"], refresh, self.clock() + float(data.get("expires_in") or 3600), LEGACY_CLIENT, [],
                           email or str(claims.get("email", "")), str(account or ""))

    async def refresh(self, http, c: Credentials) -> Credentials:
        data = await _token_request(http, self.token, {"grant_type": "refresh_token", "refresh_token": c.refresh, "client_id": LEGACY_CLIENT},
                                    "ChatGPT sign-in")
        new = self._credentials(data, data.get("refresh_token") or c.refresh, c.email)
        new.account_id = new.account_id or c.account_id
        return new

    async def revoke(self, http, c: Credentials) -> None:
        return None         # no revoke address is known for this login: the stored tokens are deleted

    async def finish(self, http, c: Credentials) -> Credentials:
        return c
