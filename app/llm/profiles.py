"""LLM profiles: which model answers, and how.

The built-in "Local" profile is the llama.cpp setup of the [llm] section; it always exists and stays the default. Other profiles
are listed in app.toml as [[llm.profiles]] and hold no secrets: a key is either stored encrypted (app/llm/secrets.py) or read
from a named Windows user environment variable (`api_key_env`), and a subscription login is stored encrypted per provider.
"""
import re
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

from app.llm.providers import catalog, thinking
from app.llm.secrets import ENV_NAME

LOCAL_ID = "local"
LEVELS = thinking.LEVELS
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
FIELDS = ("id", "name", "provider", "model", "thinking", "temperature", "max_tokens", "base_url", "api_key_env")


class ProfileError(ValueError):
    """`errors` maps a field name to what is wrong with it."""

    def __init__(self, errors: dict[str, str]):
        self.errors = errors
        super().__init__("; ".join(errors.values()))


@dataclass
class Profile:
    id: str
    name: str
    provider: str
    model: str = ""
    thinking: str = "off"
    temperature: float | None = None       # None: not sent, the provider's own default applies
    max_tokens: int | None = None          # None: not sent
    base_url: str = ""                     # custom profiles only
    api_key_env: str = ""                  # API-key profiles: the Windows user environment variable that holds the key

    @property
    def spec(self) -> catalog.Provider:
        return catalog.provider(self.provider)

    @property
    def is_local(self) -> bool:
        return self.provider == "local"

    @property
    def label(self) -> str:
        """Names the profile and the model, for logs and for 'built with' fields: 'OpenCode Go · kimi-k2'."""
        return f"{self.name} · {self.model}" if self.model else self.name

    @property
    def host(self) -> str:
        return urlsplit(self.base_url or self.spec.base_url).hostname or ""

    @property
    def allowed_hosts(self) -> frozenset:
        """The only hosts a credential of this profile may be sent to."""
        if self.provider == "custom":
            return frozenset({self.host}) if self.host else frozenset()
        return self.spec.hosts

    @property
    def sends_off_pc(self) -> bool:
        """True when what the profile is asked leaves this PC (everything except the local server and a custom address on this PC)."""
        if self.is_local:
            return False
        return not (self.provider == "custom" and self.host in ("127.0.0.1", "localhost", "::1"))

    @property
    def secret_name(self) -> str:
        return f"key-{self.id}"

    def to_dict(self) -> dict:
        """The toml form: only what is set."""
        d = asdict(self)
        return {k: v for k, v in d.items() if v not in ("", None) or k in ("id", "name", "provider")}


def local_profile(config) -> Profile:
    return Profile(LOCAL_ID, "Local", "local", config.llm_model, "off", config.llm_temperature, config.llm_max_tokens)


def parse(raw: dict, existing_ids: set[str] | None = None) -> Profile:
    """A Profile from user input or a toml table, every field checked. Raises ProfileError listing all problems at once."""
    errors: dict[str, str] = {}
    unknown = [k for k in raw if k not in FIELDS]
    for k in unknown:
        errors[k] = "Unknown field."
    pid = _text(raw.get("id"))
    name = _text(raw.get("name"))
    prov = _text(raw.get("provider"))
    model = _text(raw.get("model"))
    level = _text(raw.get("thinking")) or "off"
    base_url = _text(raw.get("base_url"))
    env = _text(raw.get("api_key_env"))
    if not ID_RE.match(pid) or pid == LOCAL_ID:
        errors["id"] = "Use 1 to 40 lowercase letters, digits or dashes (not 'local')."
    elif pid in (existing_ids or ()):
        errors["id"] = "There is a profile with this id already."
    if not 1 <= len(name) <= 60:
        errors["name"] = "Give the profile a name of up to 60 characters."
    if prov not in catalog.PROVIDERS or prov == "local":
        errors["provider"] = "Choose one of: " + ", ".join(p for p in catalog.PROVIDERS if p != "local") + "."
    if len(model) > 200:
        errors["model"] = "That model name is too long."
    if level not in LEVELS:
        errors["thinking"] = "Choose one of: " + ", ".join(LEVELS) + "."
    temperature = _number(raw.get("temperature"), errors, "temperature", 0.0, 2.0, float)
    max_tokens = _number(raw.get("max_tokens"), errors, "max_tokens", 16, 200000, int)
    spec = catalog.PROVIDERS.get(prov)
    if spec is not None:
        if prov == "custom":
            problem = check_base_url(base_url)
            if problem:
                errors["base_url"] = problem
        elif base_url:
            errors["base_url"] = "Only a custom profile has its own address."
        if env and spec.kind != "api_key":
            errors["api_key_env"] = "Only an API-key profile reads a key from an environment variable."
    if env and not ENV_NAME.match(env):
        errors["api_key_env"] = "Use the name of an environment variable, such as OPENAI_API_KEY."
    elif env and "CIVITAI" in env.upper():
        # the Civitai token is only ever sent to civitai.com, never to a language model provider
        errors["api_key_env"] = "That variable holds the Civitai token, which is only sent to civitai.com. Use the provider's own key."
    if errors:
        raise ProfileError(errors)
    return Profile(pid, name, prov, model, level, temperature, max_tokens, base_url.rstrip("/"), env)


def check_base_url(url: str) -> str:
    """'' when the address may receive a key: https, or http to this PC; no user name or password inside it."""
    parts = urlsplit(url)
    if not url:
        return "Enter the address of the server, like https://example.com/v1."
    if parts.username or parts.password or parts.query or parts.fragment:
        return "Leave the user name, password and extras out of the address."
    if not parts.hostname:
        return "Use a full address starting with https://."
    if parts.scheme == "https":
        return ""
    if parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1"):
        return ""
    return "Use https:// (http:// is only accepted for a server on this PC, like http://127.0.0.1:1234/v1)."


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _number(value, errors: dict, name: str, lo, hi, kind):
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (kind is int and not isinstance(value, int)):
        errors[name] = "Enter a whole number." if kind is int else "Enter a number."
        return None
    if not lo <= value <= hi:
        errors[name] = f"Enter a number from {lo} to {hi}."
        return None
    return kind(value)


def load_all(rows) -> tuple[list[Profile], list[str]]:
    """Profiles from the toml's [[llm.profiles]] list. A broken entry is skipped (the rest keep working); the second value says why."""
    profiles, problems, seen = [], [], set()
    for row in rows or []:
        try:
            p = parse(dict(row), seen)
        except ProfileError as e:
            problems.append(f"profile '{row.get('id', '?') if isinstance(row, dict) else '?'}': {e}")
            continue
        seen.add(p.id)
        profiles.append(p)
    return profiles, problems


def thinking_levels(profile: Profile) -> list[str]:
    return [] if profile.is_local else thinking.allowed_levels(profile.provider, profile.model)
