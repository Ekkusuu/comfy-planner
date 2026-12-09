"""Gemini subscription login: the Gemini CLI's Google sign-in and Gemini Code Assist (research section 2.1).

Authorize at accounts.google.com with the Gemini CLI's own desktop client, redirect http://localhost:8085/oauth2callback, PKCE and
state. The client id and secret are the ones published with the Gemini CLI; a desktop client's secret is not confidential
(RFC 8252) but Google's token endpoint wants it. After the sign-in the account is set up for Code Assist (loadCodeAssist, then
onboardUser when the account has no tier yet), which gives the Google Cloud project the requests are made under.
"""
import asyncio
import re
import time
from urllib.parse import quote, urlencode

from app.llm.auth.oauth import REVOKE_TIMEOUT, TOKEN_TIMEOUT, Credentials, LoginExpired, LoginSession, oauth_error
from app.llm.errors import LlmError, http_error
from app.llm.secrets import user_env

CLIENT_ID = "681255809395-oo8ft2oprdrnp9e3aqf6av3h4ib135j.apps.googleusercontent.com"
CLIENT_SECRET = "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"
SCOPES = ["https://www.googleapis.com/auth/cloud-platform", "https://www.googleapis.com/auth/userinfo.email",
          "https://www.googleapis.com/auth/userinfo.profile"]
AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
USERINFO = "https://www.googleapis.com/oauth2/v1/userinfo?alt=json"
ENDPOINT = "https://cloudcode-pa.googleapis.com"
TOKEN_HOSTS = frozenset({"oauth2.googleapis.com"})
CODE_ASSIST_HOSTS = frozenset({"cloudcode-pa.googleapis.com"})
USERINFO_HOSTS = frozenset({"www.googleapis.com"})
OPERATION = re.compile(r"^[A-Za-z0-9/_.-]{1,200}$")
POLL_SECONDS, POLL_TRIES = 5, 10
FREE_TIER = "free-tier"
LABEL = "Google sign-in"


class GeminiFlow:
    id = "gemini-login"
    label = "Google"
    auth_host = "accounts.google.com"
    redirect_host = "localhost"
    ports = (8085,)
    path = "/oauth2callback"

    def __init__(self, clock=time.time, sleep=asyncio.sleep):
        self.clock, self.sleep = clock, sleep

    def authorize_url(self, s: LoginSession) -> str:
        return AUTHORIZE + "?" + urlencode({
            "client_id": CLIENT_ID, "response_type": "code", "redirect_uri": s.redirect_uri, "scope": " ".join(SCOPES),
            "code_challenge": s.challenge, "code_challenge_method": "S256", "state": s.state, "access_type": "offline", "prompt": "consent"},
            safe=":/", quote_via=quote)

    async def exchange(self, http, s: LoginSession, params: dict) -> Credentials:
        data = await self._token({"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "code": params["code"], "grant_type": "authorization_code",
                                  "redirect_uri": s.redirect_uri, "code_verifier": s.verifier}, http)
        if not data.get("refresh_token") or not data.get("access_token"):
            raise LlmError("login", "Google didn't return a refresh token. Try signing in again (choose your account and allow access).")
        email = ""
        info = await http.send("GET", USERINFO, hosts=USERINFO_HOSTS, label=LABEL, headers={"Authorization": f"Bearer {data['access_token']}"}, timeout=TOKEN_TIMEOUT)
        if info.status_code < 400:
            try:
                email = str(info.json().get("email", ""))
            except ValueError:
                pass
        return Credentials(data["access_token"], data["refresh_token"], self.clock() + float(data.get("expires_in") or 3600), CLIENT_ID,
                           str(data.get("scope", "")).split(), email)

    async def _token(self, form: dict, http) -> dict:
        resp = await http.send("POST", TOKEN, hosts=TOKEN_HOSTS, label=LABEL, data=form, headers={"Accept": "application/json"}, timeout=TOKEN_TIMEOUT)
        if resp.status_code >= 400:
            if oauth_error(resp) == "invalid_grant":
                raise LoginExpired()
            raise http_error(LABEL, resp.status_code, resp.text, signed_in=True)
        try:
            return resp.json()
        except ValueError:
            raise LlmError("server", f"{LABEL} sent an answer the app can't read.") from None

    async def refresh(self, http, c: Credentials) -> Credentials:
        data = await self._token({"grant_type": "refresh_token", "refresh_token": c.refresh, "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}, http)
        return Credentials(data["access_token"], data.get("refresh_token") or c.refresh, self.clock() + float(data.get("expires_in") or 3600),
                           c.client_id, c.scopes, c.email, c.account_id, c.project_id, c.tier)

    async def revoke(self, http, c: Credentials) -> None:
        await http.send("POST", REVOKE, hosts=TOKEN_HOSTS, label=LABEL, data={"token": c.refresh}, timeout=REVOKE_TIMEOUT)

    async def finish(self, http, c: Credentials) -> Credentials:
        """Set the account up for Code Assist and remember its project."""
        c.project_id, c.tier = await discover_project(http, c.access, self.sleep)
        return c


# ---------- Code Assist: project discovery and onboarding ----------

def _metadata(project: str | None) -> dict:
    meta = {"ideType": "IDE_UNSPECIFIED", "platform": "PLATFORM_UNSPECIFIED", "pluginType": "GEMINI"}
    if project:
        meta["duetProject"] = project
    return meta


async def _call(http, method: str, path: str, access: str, body: dict | None = None) -> dict:
    resp = await http.send(method, f"{ENDPOINT}/v1internal{path}", hosts=CODE_ASSIST_HOSTS, label="Gemini Code Assist",
                           headers={"Authorization": f"Bearer {access}"}, json=body, timeout=TOKEN_TIMEOUT * 2)
    if resp.status_code >= 400:
        raise http_error("Gemini Code Assist", resp.status_code, resp.text, signed_in=True)
    try:
        return resp.json()
    except ValueError:
        raise LlmError("server", "Gemini Code Assist sent an answer the app can't read.") from None


def _project_id(value) -> str:
    return (value.get("id", "") if isinstance(value, dict) else value) or ""


async def discover_project(http, access: str, sleep=asyncio.sleep) -> tuple[str, str]:
    """(Google Cloud project id, tier id) for the signed-in account. Raises LlmError(config) when the account needs a project of its own."""
    own = user_env("GOOGLE_CLOUD_PROJECT") or user_env("GOOGLE_CLOUD_PROJECT_ID")      # a Workspace / paid account names its project here
    body = {"metadata": _metadata(own)}
    if own:
        body["cloudaicompanionProject"] = own
    info = await _call(http, "POST", ":loadCodeAssist", access, body)
    tier = (info.get("currentTier") or {}).get("id", "")
    project = _project_id(info.get("cloudaicompanionProject")) or (own or "")
    if tier and project:
        return project, tier
    tiers = info.get("allowedTiers") or [{"id": FREE_TIER}]
    chosen = next((t for t in tiers if isinstance(t, dict) and t.get("isDefault")), tiers[0])
    tier = chosen.get("id") or FREE_TIER
    if tier != FREE_TIER and not own:
        raise LlmError("config", "This Google account needs a Google Cloud project for Gemini Code Assist. Set the user environment variable "
                                 "GOOGLE_CLOUD_PROJECT to its id and sign in again.")
    body = {"tierId": tier, "metadata": _metadata(own if tier != FREE_TIER else None)}
    if own and tier != FREE_TIER:
        body["cloudaicompanionProject"] = own
    op = await _call(http, "POST", ":onboardUser", access, body)
    for _ in range(POLL_TRIES):
        if op.get("done"):
            break
        name = op.get("name", "")
        if not OPERATION.match(name):
            break
        await sleep(POLL_SECONDS)
        op = await _call(http, "GET", f"/{name}", access)
    project = _project_id((op.get("response") or {}).get("cloudaicompanionProject")) or (own or "")
    if not op.get("done") or not project:
        raise LlmError("server", "Google didn't finish setting up Gemini Code Assist for this account. Try again in a minute.")
    return project, tier


async def quota_models(http, access: str, project: str) -> list[str]:
    """The model ids the account can use, from its quota buckets."""
    data = await _call(http, "POST", ":retrieveUserQuota", access, {"project": project})
    seen: list[str] = []
    for bucket in data.get("buckets") or []:
        mid = bucket.get("modelId") if isinstance(bucket, dict) else None
        if isinstance(mid, str) and mid not in seen:
            seen.append(mid)
    return seen
