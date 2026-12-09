"""Model lists: what each connected provider says it offers, fetched live and kept for a few minutes, each model with the thinking
control it has (providers/thinking.py).

API-key providers: GET /models (Google: /v1beta/models). The ChatGPT sign-in asks for a Codex-style list (`models` with `slug` and
`supported_reasoning_levels`) and falls back to the known names when the service gives no list of that shape. Google's Code Assist lists
the models in the account's quota, and falls back to the catalog names when that fails. Local is the list of model files in [llm.models].
The models are the ones the provider lists: no other name is accepted anywhere (see app/llm_routes.py).
"""
import time

from app.llm.auth import google
from app.llm.connections import Connection
from app.llm.errors import LlmError, http_error
from app.llm.providers import chat_completions, gemini, modelsdev, thinking
from app.version import __version__

TTL = 300          # seconds a list is kept
LIST_TIMEOUT = 20


def codex_models(data) -> list[dict]:
    """The models of a Codex-style list: [{"id", "name", "levels", "default"}]. [] when the answer has no such list."""
    rows = data.get("models") if isinstance(data, dict) else None
    out = []
    for row in rows if isinstance(rows, list) else []:
        slug = row.get("slug") if isinstance(row, dict) else None
        if not isinstance(slug, str) or row.get("visibility") in ("hide", "none"):
            continue
        levels = [x.get("effort") if isinstance(x, dict) else x for x in row.get("supported_reasoning_levels") or []]
        out.append({"id": slug, "name": row.get("display_name") or slug, "levels": [x for x in levels if isinstance(x, str)],
                    "default": row.get("default_reasoning_level") or ""})
    return sorted(out, key=lambda m: m["id"])


class ModelLists:
    def __init__(self, http, auth_for, logins, config, catalogue: modelsdev.ModelsDev, clock=time.monotonic):
        self.http, self.auth_for, self.logins, self.config, self.catalogue, self.clock = http, auth_for, logins, config, catalogue, clock
        self._cache: dict[tuple, tuple[float, dict]] = {}

    def invalidate(self, vendor: str | None = None):
        for key in [k for k in self._cache if vendor is None or k[0] == vendor]:
            del self._cache[key]

    async def get(self, conn: Connection | None, refresh: bool = False, key: str | None = None) -> dict:
        """{"models": [{"id", "name", "thinking": {"levels", "default"} | None}], "source": "live" | "known" | "config", "message": str}.
        `key` is an API key that is being checked and not saved yet: such a list is never kept."""
        if conn is None:
            return {"models": [{"id": n, "name": n, "thinking": None} for n in self.config.llm_models], "source": "config", "message": ""}
        cache_key = (conn.vendor, conn.method, conn.env, conn.base_url)
        hit = self._cache.get(cache_key)
        if key is None and hit and not refresh and self.clock() - hit[0] < TTL:
            return hit[1]
        result = await self._fetch(conn, key)
        await self._describe(conn, result["models"])
        if key is None:
            self._cache[cache_key] = (self.clock(), result)
        return result

    async def _describe(self, conn: Connection, models: list[dict]):
        """Give each model its thinking control: from what the provider's list said, else models.dev, else the model's name."""
        catalogue = await self.catalogue.catalogue()
        for m in models:
            listed = None
            if "levels" in m:
                listed = {"levels": m.pop("levels"), "default": m.pop("default", "")}
            elif "reasoning" in m:
                listed = {"reasoning": m.pop("reasoning")}
            control = thinking.describe(conn.provider, m["id"], modelsdev.find(catalogue, conn.provider, m["id"]), listed)
            m["thinking"] = control.to_dict() if control else None

    async def _fetch(self, conn: Connection, key: str | None) -> dict:
        spec = conn.spec
        if spec.kind == "login":
            return await self._login_models(conn)
        url = f"{(conn.base_url or spec.base_url).rstrip('/')}/models" if conn.vendor == "custom" else spec.models_url
        params = {"pageSize": "1000"} if spec.api == "gemini" else None
        resp = await self.http.send("GET", url, hosts=conn.allowed_hosts, label=conn.label, headers=await self.auth_for(conn, key).headers(),
                                    params=params, timeout=LIST_TIMEOUT)
        if resp.status_code >= 400:
            raise http_error(conn.label, resp.status_code, resp.text, resp.headers)
        try:
            data = resp.json()
        except ValueError:
            raise LlmError("server", f"{conn.label} sent a model list the app can't read.") from None
        models = gemini.model_ids(data) if spec.api == "gemini" else chat_completions.model_ids(data, conn.provider)
        return {"models": models, "source": "live", "message": ""}

    async def _login_models(self, conn: Connection) -> dict:
        known = [{"id": m, "name": m} for m in conn.spec.known_models]
        if conn.provider != "gemini-login":
            return await self._chatgpt_models(conn, known)
        try:
            creds = await self.logins.ensure_project(conn.provider)
            ids = await google.quota_models(self.http, creds.access, creds.project_id)
        except LlmError as e:
            if e.kind == "login":
                raise
            return {"models": known, "source": "known", "message": f"Google's list for this account couldn't be read ({e.message}); these are the usual names."}
        if not ids:
            return {"models": known, "source": "known", "message": "Google listed no models for this account; these are the usual names."}
        return {"models": [{"id": m, "name": m} for m in sorted(ids)], "source": "live", "message": ""}

    async def _chatgpt_models(self, conn: Connection, known: list[dict]) -> dict:
        """UNVERIFIED against a real sign-in: the Codex backend answers GET {base}/models?client_version=... with `models[].slug`,
        `supported_reasoning_levels` and `default_reasoning_level`; whether the sign-in's own service does is not known."""
        spec = conn.spec
        try:
            auth = self.auth_for(conn)
            resp = await self.http.send("GET", f"{spec.base_url}/models", hosts=conn.allowed_hosts, label=conn.label, headers=await auth.headers(),
                                        params={"client_version": __version__}, timeout=LIST_TIMEOUT)
            if resp.status_code == 401:
                raise LlmError("login", f"{conn.label} refused the sign-in. Connect it again in Settings.")
            listed = codex_models(resp.json()) if resp.status_code < 400 else []
        except LlmError as e:
            if e.kind == "login":
                raise
            listed = []
        except ValueError:
            listed = []
        if listed:
            return {"models": listed, "source": "live", "message": ""}
        return {"models": known, "source": "known", "message": "The sign-in gives no model list; these are the known names."}
