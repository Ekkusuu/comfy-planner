"""HTTP routes for connecting language model providers, the model in use, and subscription sign-ins (documented in private/docs/llm-providers-api.md).

A connection is one provider connected one way (an API key, a key from an environment variable, a browser sign-in) and holds no secret:
a key is stored encrypted by POST .../connections, a sign-in is stored encrypted per provider. No answer of any route contains a key or a
token. The model in use is chosen only from the lists of connected providers, and none of the connecting is offered to MCP agents
(they may only switch the model in use).
"""
import asyncio
import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app import settings
from app.llm import views
from app.llm.connections import LOCAL, ConnectionInvalid, parse
from app.llm.errors import LlmError
from app.llm.providers import catalog
from app.llm.secrets import SecretError, user_env

KEY_RE = re.compile(r"^[\x21-\x7e]{8,512}$")          # printable ASCII, no spaces, no line breaks
STATUS = {"login": 409, "config": 409}                # everything else is the provider's problem: 502


def ensure_can_switch(st):
    """The model in use is not changed while planning or a card build runs: it would move the call to another model half way."""
    if st.lease.active or st.planner.busy:
        raise HTTPException(409, "Planning or a card build is running. Switch the language model when it has finished.")


def register_llm_routes(app: FastAPI):
    def S(request: Request):
        return request.app.state

    @app.exception_handler(LlmError)
    async def _llm_error(request, exc):
        return JSONResponse({"detail": exc.message, "kind": exc.kind}, status_code=STATUS.get(exc.kind, 502))

    @app.exception_handler(ConnectionInvalid)
    async def _connection_invalid(request, exc):
        return JSONResponse({"detail": str(exc), "errors": exc.errors}, status_code=422)

    @app.exception_handler(SecretError)
    async def _secret_error(request, exc):
        return JSONResponse({"detail": str(exc), "kind": "config"}, status_code=409)

    async def save(st, changes: dict):
        async with st.config_lock:
            await asyncio.to_thread(settings.write, st.config_path, changes)
            settings.apply(st.config, st.config_path)

    def provider(st, vendor: str) -> dict:
        return views.provider_view(catalog.vendor(vendor), st.config, st.llm_runtime)

    # ---------- providers and connections ----------

    @app.get("/api/llm")
    async def overview(request: Request):
        """Every provider (Local and the connected ones first, with how each is connected) and the model in use."""
        st = S(request)
        return views.overview(st.config, st.llm_runtime)

    @app.post("/api/llm/connections")
    async def connect(request: Request, body: dict):
        """Connect a provider one way: {"vendor", "method": "key" | "env" | "login", "api_key"?, "env"?, "base_url"?}. The connection is
        checked by fetching the provider's model list; when that fails nothing is saved and the answer says why. A sign-in must have
        finished first (the /api/llm/login routes). Connecting again replaces the earlier way, and what it left behind (a key, a sign-in) is removed."""
        st = S(request)
        rt = st.llm_runtime
        body = dict(body)
        api_key = body.pop("api_key", None)
        conn = parse(body)
        errors: dict[str, str] = {}
        if conn.method == "key":
            if isinstance(api_key, str) and api_key.strip():
                if not KEY_RE.match(api_key.strip()):
                    errors["api_key"] = "Paste the key as it is (8 to 512 characters, no spaces)."
            elif conn.vendor != "custom":
                errors["api_key"] = "Paste the key."
        elif api_key:
            errors["api_key"] = "A key is only entered when connecting with an API key."
        if conn.method == "env" and not user_env(conn.env):
            errors["env"] = f"The variable {conn.env} is empty or not set. It is read from the Windows user environment."
        if errors:
            raise ConnectionInvalid(errors)
        if conn.method == "login" and not rt.logins.account(conn.provider)["signed_in"]:
            raise LlmError("login", f"Not signed in to {conn.label}. Sign in first.")
        key = api_key.strip() if conn.method == "key" and isinstance(api_key, str) and api_key.strip() else None
        await rt.models.get(conn, refresh=True, key=key)           # raises LlmError when the provider refuses: nothing is saved then
        old = st.config.connection(conn.vendor)
        if key:
            await asyncio.to_thread(rt.store.save, conn.secret_name, {"api_key": key})
        elif old is not None:
            rt.store.delete(conn.secret_name)            # no new key: an older one is not kept for a different way (or for a server that needs none)
        if old is not None and old.method == "login" and (conn.method != "login" or old.provider != conn.provider):
            await rt.logins.logout(old.provider)
        await save(st, {settings.CONNECTIONS: [*(c for c in st.config.llm_connections if c.vendor != conn.vendor), conn]})
        rt.forget(conn.vendor)
        return provider(st, conn.vendor)

    @app.delete("/api/llm/connections/{vendor}")
    async def disconnect(request: Request, vendor: str):
        """Disconnect a provider: its stored key is deleted, a sign-in is signed out (the provider is asked to revoke it). When it
        was the one in use, Local answers again; that is refused while planning or a card build runs."""
        st = S(request)
        rt = st.llm_runtime
        conn = st.config.connection(vendor)
        if conn is None:
            raise HTTPException(404, "That provider is not connected.")
        changes = {settings.CONNECTIONS: [c for c in st.config.llm_connections if c.vendor != vendor]}
        if st.config.llm_active == vendor:
            ensure_can_switch(st)
            changes |= {"llm_active": LOCAL, "llm_active_model": "", "llm_active_thinking": ""}
        await save(st, changes)
        rt.store.delete(conn.secret_name)
        if conn.method == "login":
            await rt.logins.logout(conn.provider)
        rt.forget(vendor)
        return provider(st, vendor)

    # ---------- models and the model in use ----------

    @app.get("/api/llm/models")
    async def models(request: Request, refresh: bool = False):
        """The models of every connected provider, grouped by provider (Local first), from the providers' own lists (kept 5 minutes;
        refresh=true asks again). Each model has its thinking control: {"levels": [...], "default": str}, or null when it has none.
        A provider whose list can't be read has `error` and no models."""
        st = S(request)
        rt = st.llm_runtime

        async def group(conn):
            vendor = catalog.vendor(conn.vendor if conn else LOCAL)
            try:
                listing = await rt.models.get(conn, refresh)
            except LlmError as e:
                return {"id": vendor.id, "label": vendor.label, "models": [], "message": "", "error": e.message}
            return {"id": vendor.id, "label": vendor.label, "models": listing["models"], "message": listing["message"], "error": ""}

        groups = await asyncio.gather(group(None), *(group(c) for c in st.config.llm_connections))
        return {"active": views.active_view(st.config), "groups": groups}

    @app.put("/api/llm/active")
    async def set_active(request: Request, body: dict):
        """Choose the model in use: {"provider": "local" or a connected provider, "model": a model that provider lists, "thinking"?: a
        level that model supports, "" or left out for the provider's default}. A model the provider does not list is refused. Applies at
        once, and is refused while planning or a card build runs."""
        st = S(request)
        vendor, model, level = (str(body.get(k) or "").strip() for k in ("provider", "model", "thinking"))
        conn = None
        if vendor != LOCAL:
            conn = st.config.connection(vendor)
            if conn is None:
                raise HTTPException(409, "That provider is not connected. Connect it in Settings first.")
        listing = await st.llm_runtime.models.get(conn)
        entry = next((m for m in listing["models"] if m["id"] == model), None)
        if entry is None:
            raise ConnectionInvalid({"model": "Choose one of the models the provider lists."})
        control = entry["thinking"]
        if level and not (control and level in control["levels"]):
            raise ConnectionInvalid({"thinking": f"{model} has no '{level}' level." if control else f"{model} has no thinking setting."})
        now = st.config.active
        if (vendor, model, level) != (now.vendor, now.model, now.thinking):
            ensure_can_switch(st)
        changes = {"llm_active": vendor, "llm_active_model": model, "llm_active_thinking": level}
        if conn is None:
            changes = {"llm_active": LOCAL, "llm_active_model": "", "llm_active_thinking": "", "llm_model": model}
        await save(st, changes)
        return {"active": views.active_view(st.config)}

    # ---------- sign-ins (the ways a provider can be connected with a browser) ----------

    def login_provider(provider: str) -> str:
        if provider not in catalog.login_providers():
            raise KeyError(f"sign-in '{provider}'")
        return provider

    @app.get("/api/llm/login/{provider}")
    async def login_status(request: Request, provider: str):
        """Poll this while a sign-in runs: state is idle | waiting | exchanging | done | error | cancelled | timeout."""
        return S(request).llm_runtime.logins.status(login_provider(provider))

    @app.post("/api/llm/login/{provider}")
    async def login_start(request: Request, provider: str):
        """Start a sign-in: the app opens the provider's sign-in page in the default browser and waits (5 minutes) for it to come back.
        `authorize_url` is the address, for a button when the browser did not open. When it is done, connect the provider with method "login"."""
        return await S(request).llm_runtime.logins.start(login_provider(provider))

    @app.post("/api/llm/login/{provider}/cancel")
    async def login_cancel(request: Request, provider: str):
        return await S(request).llm_runtime.logins.cancel(login_provider(provider))

    @app.post("/api/llm/login/{provider}/paste")
    async def login_paste(request: Request, provider: str, body: dict):
        """For a browser on another PC: paste the address it ended up on after signing in (it starts with http://localhost), or the bare code."""
        return S(request).llm_runtime.logins.paste(login_provider(provider), str(body.get("text", "")))
