"""How profiles are shown to the UI (and to MCP agents, through get_settings): everything but secrets."""
from urllib.parse import urlsplit

from app.llm.profiles import Profile, thinking_levels
from app.llm.providers import catalog
from app.llm.secrets import user_env


def public_address(url: str) -> str:
    """An address as it may be shown: without any user name or password."""
    parts = urlsplit(url)
    return parts._replace(netloc=parts.netloc.rpartition("@")[2]).geturl() if parts.username or parts.password else url


def key_state(profile: Profile, runtime) -> dict:
    """Where the profile's API key comes from. Never the key itself."""
    stored = runtime.store.exists(profile.secret_name)
    env_found = bool(profile.api_key_env and user_env(profile.api_key_env))
    return {"source": "stored" if stored else "env" if env_found else "none", "stored": stored, "env_var": profile.api_key_env, "env_found": env_found}


def problem(profile: Profile, config, runtime) -> str:
    """Why the profile can't be used yet ('' when it can)."""
    if profile.is_local:
        if not config.llm_binary.is_file():
            return "llama-server was not found. Set its path in Settings, under Advanced model settings."
        model = config.llm_models.get(config.llm_model)
        return "" if model is not None and model.is_file() else "The local model file was not found. Choose a model in Settings."
    if not profile.model:
        return "Choose a model."
    spec = profile.spec
    if spec.kind == "login":
        return "" if runtime.logins.account(profile.provider)["signed_in"] else f"Not signed in. Use Sign in for {spec.label}."
    if profile.provider != "custom" and key_state(profile, runtime)["source"] == "none":
        return "No API key yet: enter one, or name the environment variable that holds it."
    return ""


def profile_view(profile: Profile, config, runtime) -> dict:
    spec = profile.spec
    out = {"id": profile.id, "name": profile.name, "provider": profile.provider, "provider_label": spec.label, "kind": spec.kind,
           "model": profile.model, "thinking": profile.thinking, "thinking_levels": thinking_levels(profile),
           "temperature": profile.temperature, "max_tokens": profile.max_tokens,
           "base_url": public_address(profile.base_url), "api_key_env": profile.api_key_env,
           "built_in": profile.is_local, "active": profile.id == config.active_profile.id,
           "sends_off_pc": profile.sends_off_pc, "label": profile.label}
    if spec.kind == "api_key":
        out["key"] = key_state(profile, runtime)
    if spec.kind == "login":
        out["login"] = runtime.logins.account(profile.provider)
    out["problem"] = problem(profile, config, runtime)
    out["ready"] = not out["problem"]
    return out


def profiles_view(config, runtime) -> dict:
    return {"active": config.active_profile.id, "sends_off_pc": config.active_profile.sends_off_pc,
            "profiles": [profile_view(p, config, runtime) for p in config.profiles]}


def providers_view() -> list[dict]:
    """What the UI offers when a profile is made."""
    return [{"id": p.id, "label": p.label, "kind": p.kind, "needs_base_url": p.id == "custom", "env_hint": p.env_hint, "note": p.note,
             "known_models": list(p.known_models), "login": p.kind == "login"} for p in catalog.PROVIDERS.values() if p.kind != "local"]
