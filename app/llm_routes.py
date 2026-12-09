"""HTTP routes for LLM profiles, API keys, model lists and subscription logins (documented in private/docs/llm-providers-api.md).

Profiles hold no secrets: a key is stored encrypted by PUT .../key (or read from a Windows user environment variable the profile names),
a login is stored encrypted per provider. No answer of any route contains a key or a token, and none of this is offered to MCP agents
(they may only switch the active profile).
"""
import asyncio
import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app import settings
from app.llm import views
from app.llm.errors import LlmError
from app.llm.profiles import FIELDS, Profile, ProfileError, parse
from app.llm.providers import catalog
from app.llm.secrets import SecretError

KEY_RE = re.compile(r"^[\x21-\x7e]{8,512}$")          # printable ASCII, no spaces, no line breaks
STATUS = {"login": 409, "config": 409}                # everything else is the provider's problem: 502


def ensure_can_switch(st):
    """The active profile is not changed while planning or a card build runs: it would move the call to another model half way."""
    if st.lease.active or st.planner.busy:
        raise HTTPException(409, "Planning or a card build is running. Switch the LLM profile when it has finished.")


def register_llm_routes(app: FastAPI):
    def S(request: Request):
        return request.app.state

    @app.exception_handler(LlmError)
    async def _llm_error(request, exc):
        return JSONResponse({"detail": exc.message, "kind": exc.kind}, status_code=STATUS.get(exc.kind, 502))

    @app.exception_handler(ProfileError)
    async def _profile_error(request, exc):
        return JSONResponse({"detail": str(exc), "errors": exc.errors}, status_code=422)

    @app.exception_handler(SecretError)
    async def _secret_error(request, exc):
        return JSONResponse({"detail": str(exc), "kind": "config"}, status_code=409)

    def find(st, profile_id: str) -> Profile:
        for p in st.config.profiles:
            if p.id == profile_id:
                return p
        raise KeyError(f"LLM profile '{profile_id}'")

    def view(st, profile: Profile) -> dict:
        return views.profile_view(profile, st.config, st.llm_runtime)

    async def save_profiles(st, profiles: list[Profile]):
        async with st.config_lock:
            await asyncio.to_thread(settings.write, st.config_path, {settings.PROFILES: profiles})
            settings.apply(st.config, st.config_path)

    # ---------- providers and profiles ----------

    @app.get("/api/llm/providers")
    async def providers():
        """What a profile can be: each provider, whether it needs a key, a login or an address."""
        return views.providers_view()

    @app.get("/api/llm/profiles")
    async def list_profiles(request: Request):
        st = S(request)
        return views.profiles_view(st.config, st.llm_runtime)

    @app.post("/api/llm/profiles")
    async def create_profile(request: Request, body: dict):
        """Make a profile. `id` may be left out (it is made from the name). The key is set afterwards with PUT .../key."""
        st = S(request)
        taken = {p.id for p in st.config.profiles}
        body = dict(body)
        if not body.get("id"):
            base = re.sub(r"[^a-z0-9]+", "-", str(body.get("name", "")).lower()).strip("-")[:30] or "profile"
            body["id"] = next(c for c in [base, *(f"{base}-{n}" for n in range(2, 100))] if c not in taken)
        profile = parse(body, taken)
        await save_profiles(st, [*st.config.llm_profiles, profile])
        return view(st, profile)

    @app.put("/api/llm/profiles/{profile_id}")
    async def update_profile(request: Request, profile_id: str, body: dict):
        """Change fields of a profile (only the ones sent). Changing the provider or a custom address removes a stored key, so a key is never
        sent to a host it was not entered for."""
        st = S(request)
        old = find(st, profile_id)
        if old.is_local:
            raise HTTPException(400, "The Local profile is built in. Its settings are the Advanced model settings.")
        if "id" in body and body["id"] != old.id:
            raise ProfileError({"id": "A profile's id can't be changed."})
        merged = {**{k: getattr(old, k) for k in FIELDS}, **body}
        new = parse(merged, {p.id for p in st.config.llm_profiles if p.id != old.id})
        removed = False
        if (new.provider, new.host) != (old.provider, old.host) and st.llm_runtime.store.exists(old.secret_name):
            st.llm_runtime.store.delete(old.secret_name)
            removed = True
        await save_profiles(st, [new if p.id == old.id else p for p in st.config.llm_profiles])
        st.llm_runtime.forget(old.id)
        return {**view(st, new), "key_removed": removed}

    @app.delete("/api/llm/profiles/{profile_id}")
    async def delete_profile(request: Request, profile_id: str):
        """Delete a profile and its stored key (a subscription login belongs to the provider and stays until logout)."""
        st = S(request)
        profile = find(st, profile_id)
        if profile.is_local:
            raise HTTPException(400, "The Local profile can't be deleted.")
        if st.config.active_profile.id == profile.id:
            raise HTTPException(409, "This is the active profile. Switch to another one first.")
        await save_profiles(st, [p for p in st.config.llm_profiles if p.id != profile.id])
        st.llm_runtime.store.delete(profile.secret_name)
        st.llm_runtime.forget(profile.id)
        return {"deleted": profile.id}

    @app.put("/api/llm/profiles/{profile_id}/key")
    async def set_key(request: Request, profile_id: str, body: dict):
        """Store the profile's API key, encrypted with Windows DPAPI. The answer never contains it."""
        st = S(request)
        profile = find(st, profile_id)
        if profile.spec.kind != "api_key":
            raise HTTPException(400, "This profile doesn't use an API key.")
        key = body.get("api_key")
        if not isinstance(key, str) or not KEY_RE.match(key.strip()):
            raise ProfileError({"api_key": "Paste the key as it is (8 to 512 characters, no spaces)."})
        await asyncio.to_thread(st.llm_runtime.store.save, profile.secret_name, {"api_key": key.strip()})
        st.llm_runtime.forget(profile.id)
        return view(st, profile)

    @app.delete("/api/llm/profiles/{profile_id}/key")
    async def delete_key(request: Request, profile_id: str):
        st = S(request)
        profile = find(st, profile_id)
        st.llm_runtime.store.delete(profile.secret_name)
        st.llm_runtime.forget(profile.id)
        return view(st, profile)

    # ---------- the active profile ----------

    @app.get("/api/llm/active")
    async def get_active(request: Request):
        st = S(request)
        return {"active": st.config.active_profile.id, "sends_off_pc": st.config.active_profile.sends_off_pc, "profile": view(st, st.config.active_profile)}

    @app.put("/api/llm/active")
    async def set_active(request: Request, body: dict):
        """Switch the profile that answers. Applies at once, no restart. Refused while planning or a card build runs."""
        st = S(request)
        profile = find(st, str(body.get("profile", "")))
        if profile.id != st.config.active_profile.id:
            ensure_can_switch(st)
        clean = settings.validate({"llm_active": profile.id}, st.config)
        async with st.config_lock:
            await asyncio.to_thread(settings.write, st.config_path, clean)
            settings.apply(st.config, st.config_path)
        return {"active": st.config.active_profile.id, "sends_off_pc": st.config.active_profile.sends_off_pc, "profile": view(st, st.config.active_profile)}

    # ---------- models and test ----------

    @app.get("/api/llm/profiles/{profile_id}/models")
    async def profile_models(request: Request, profile_id: str, refresh: bool = False):
        """The models the provider offers (live, kept 5 minutes; refresh=true asks again), each with the thinking levels it allows."""
        st = S(request)
        return await st.llm_runtime.models.get(find(st, profile_id), refresh)

    @app.post("/api/llm/profiles/{profile_id}/test")
    async def test_profile(request: Request, profile_id: str):
        """One tiny call through the profile. Always 200: {"ok", "kind", "message", "seconds"}. The Local profile is only checked, not started."""
        st = S(request)
        return await st.llm_runtime.test(find(st, profile_id))

    # ---------- subscription logins ----------

    def login_provider(provider: str) -> str:
        if provider not in catalog.login_providers():
            raise KeyError(f"sign-in '{provider}'")
        return provider

    @app.get("/api/llm/login")
    async def login_overview(request: Request):
        st = S(request)
        return {p: st.llm_runtime.logins.status(p) for p in catalog.login_providers()}

    @app.get("/api/llm/login/{provider}")
    async def login_status(request: Request, provider: str):
        """Poll this while a sign-in runs: state is idle | waiting | exchanging | done | error | cancelled | timeout."""
        return S(request).llm_runtime.logins.status(login_provider(provider))

    @app.post("/api/llm/login/{provider}")
    async def login_start(request: Request, provider: str):
        """Start a sign-in: the app opens the provider's sign-in page in the default browser and waits (5 minutes) for it to come back.
        `authorize_url` is the address, for a button when the browser did not open."""
        return await S(request).llm_runtime.logins.start(login_provider(provider))

    @app.post("/api/llm/login/{provider}/cancel")
    async def login_cancel(request: Request, provider: str):
        return await S(request).llm_runtime.logins.cancel(login_provider(provider))

    @app.post("/api/llm/login/{provider}/paste")
    async def login_paste(request: Request, provider: str, body: dict):
        """For a browser on another PC: paste the address it ended up on after signing in (it starts with http://localhost), or the bare code."""
        return S(request).llm_runtime.logins.paste(login_provider(provider), str(body.get("text", "")))

    @app.post("/api/llm/logout/{provider}")
    async def logout(request: Request, provider: str):
        """Ask the provider to revoke the login (best effort) and delete the stored tokens."""
        return await S(request).llm_runtime.logins.logout(login_provider(provider))
