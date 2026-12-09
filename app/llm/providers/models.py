"""Model lists: what each provider says it offers, fetched live and kept for a few minutes.

API-key providers: GET /models (Google: /v1beta/models). Subscription logins have no public list: ChatGPT shows the names from
the catalog; Google's Code Assist lists the models in the account's quota (and falls back to the catalog names when that fails).
The model field of a profile accepts any name, so a model missing from a list can still be typed in.
"""
import time

from app.llm.auth import google
from app.llm.errors import LlmError, http_error
from app.llm.profiles import Profile, thinking_levels
from app.llm.providers import chat_completions, gemini

TTL = 300          # seconds a list is kept
LIST_TIMEOUT = 20


class ModelLists:
    def __init__(self, http, auth_for, logins, config, clock=time.monotonic):
        self.http, self.auth_for, self.logins, self.config, self.clock = http, auth_for, logins, config, clock
        self._cache: dict[tuple, tuple[float, dict]] = {}

    def invalidate(self, profile_id: str | None = None):
        for key in [k for k in self._cache if profile_id is None or k[0] == profile_id]:
            del self._cache[key]

    async def get(self, profile: Profile, refresh: bool = False) -> dict:
        """{"models": [{"id", "name", "thinking"}], "source": "live" | "known" | "config", "cached": bool, "message": str}."""
        key = (profile.id, profile.provider, profile.base_url)
        hit = self._cache.get(key)
        if hit and not refresh and self.clock() - hit[0] < TTL:
            return {**hit[1], "cached": True}
        result = await self._fetch(profile)
        result["models"] = [{**m, "thinking": thinking_levels(Profile(profile.id, profile.name, profile.provider, m["id"]))} for m in result["models"]]
        result["cached"] = False
        self._cache[key] = (self.clock(), result)
        return result

    async def _fetch(self, profile: Profile) -> dict:
        spec = profile.spec
        if profile.is_local:
            return {"models": [{"id": n, "name": n} for n in self.config.llm_models], "source": "config", "message": ""}
        if spec.kind == "login":
            return await self._login_models(profile)
        url = f"{(profile.base_url or spec.base_url).rstrip('/')}/models" if profile.provider == "custom" else spec.models_url
        params = {"pageSize": "1000"} if spec.api == "gemini" else None
        resp = await self.http.send("GET", url, hosts=profile.allowed_hosts, label=profile.name, headers=await self.auth_for(profile).headers(),
                                    params=params, timeout=LIST_TIMEOUT)
        if resp.status_code >= 400:
            raise http_error(profile.name, resp.status_code, resp.text, resp.headers)
        try:
            data = resp.json()
        except ValueError:
            raise LlmError("server", f"{profile.name} sent a model list the app can't read.") from None
        models = gemini.model_ids(data) if spec.api == "gemini" else chat_completions.model_ids(data, profile.provider)
        return {"models": models, "source": "live", "message": ""}

    async def _login_models(self, profile: Profile) -> dict:
        known = [{"id": m, "name": m} for m in profile.spec.known_models]
        if profile.provider != "gemini-login":
            return {"models": known, "source": "known", "message": "A ChatGPT subscription has no public model list; these are the known names. Any other name can be typed in."}
        try:
            creds = await self.logins.ensure_project(profile.provider)
            ids = await google.quota_models(self.http, creds.access, creds.project_id)
        except LlmError as e:
            if e.kind == "login":
                raise
            return {"models": known, "source": "known", "message": f"Google's list for this account couldn't be read ({e.message}); these are the usual names."}
        if not ids:
            return {"models": known, "source": "known", "message": "Google listed no models for this account; these are the usual names."}
        return {"models": [{"id": m, "name": m} for m in sorted(ids)], "source": "live", "message": ""}
