"""Connections: which providers are connected, and which model of which one answers.

A connection is one vendor (OpenAI, DeepSeek ...) connected one way: with an API key typed into the app (stored encrypted, see
app/llm/secrets.py), with an API key read from a named Windows user environment variable, or with a browser sign-in (the tokens are
stored encrypted per provider). Connections are listed in app.toml as [[llm.connections]] and hold no secret: only the way, the variable's
name and, for a custom server, its address. The built-in Local vendor needs no connection and is always there.

The active selection (`Active`) is the connection, the model and the thinking level that answer now.
"""
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.llm.providers import catalog
from app.llm.secrets import ENV_NAME

LOCAL = "local"
METHODS = ("key", "env", "login")
FIELDS = ("vendor", "method", "env", "base_url")


class ConnectionInvalid(ValueError):
    """`errors` maps a field name to what is wrong with it."""

    def __init__(self, errors: dict[str, str]):
        self.errors = errors
        super().__init__("; ".join(errors.values()))


@dataclass(frozen=True)
class Connection:
    vendor: str
    method: str                 # "key" (stored encrypted, or none at all for a custom server), "env" or "login"
    env: str = ""               # method "env": the Windows user environment variable that holds the key
    base_url: str = ""          # custom only

    @property
    def vendor_spec(self) -> catalog.Vendor:
        return catalog.vendor(self.vendor)

    @property
    def provider(self) -> str:
        """The catalog provider this connection uses: the sign-in's for "login", the API key's otherwise."""
        return self.vendor_spec.method("login" if self.method == "login" else "key").provider

    @property
    def spec(self) -> catalog.Provider:
        return catalog.provider(self.provider)

    @property
    def label(self) -> str:
        """The name shown to the user and in messages: 'OpenAI', 'DeepSeek'."""
        return self.vendor_spec.label

    @property
    def host(self) -> str:
        return urlsplit(self.base_url or self.spec.base_url).hostname or ""

    @property
    def allowed_hosts(self) -> frozenset:
        """The only hosts a credential of this connection may be sent to."""
        if self.vendor == "custom":
            return frozenset({self.host}) if self.host else frozenset()
        return self.spec.hosts

    @property
    def sends_off_pc(self) -> bool:
        """True when what is asked leaves this PC (everything except a custom address on this PC)."""
        return not (self.vendor == "custom" and self.host in ("127.0.0.1", "localhost", "::1"))

    @property
    def secret_name(self) -> str:
        return f"key-{self.vendor}"

    def to_dict(self) -> dict:
        """The toml form: only what is set."""
        return {"vendor": self.vendor, "method": self.method, **({"env": self.env} if self.env else {}),
                **({"base_url": self.base_url} if self.base_url else {})}


@dataclass(frozen=True)
class Active:
    """What answers now. `connection` is None for the Local vendor, whose model is the one chosen under [llm] model."""
    connection: Connection | None
    model: str
    thinking: str = ""          # a level in the provider's own words, "" = the provider's default

    @property
    def is_local(self) -> bool:
        return self.connection is None

    @property
    def vendor(self) -> str:
        return LOCAL if self.connection is None else self.connection.vendor

    @property
    def sends_off_pc(self) -> bool:
        return self.connection is not None and self.connection.sends_off_pc

    @property
    def label(self) -> str:
        """Names the vendor and the model, for logs and for 'built with' fields: 'DeepSeek · deepseek-chat'. Local is just the model."""
        return self.model if self.connection is None else f"{self.connection.label} · {self.model}"


def parse(raw: dict) -> Connection:
    """A Connection from user input or a toml table, every field checked. Raises ConnectionInvalid listing all problems at once."""
    errors: dict[str, str] = {}
    for key in raw:
        if key not in FIELDS:
            errors[key] = "Unknown field."
    vendor_id, method = _text(raw.get("vendor")), _text(raw.get("method")) or "key"
    env, base_url = _text(raw.get("env")), _text(raw.get("base_url"))
    spec = catalog.VENDORS.get(vendor_id)
    if spec is None or vendor_id == LOCAL:
        errors["vendor"] = "Choose one of: " + ", ".join(v for v in catalog.VENDORS if v != LOCAL) + "."
    if method not in METHODS:
        errors["method"] = "Choose one of: " + ", ".join(METHODS) + "."
    elif spec is not None and spec.method("login" if method == "login" else "key") is None:
        errors["method"] = f"{spec.label} can't be connected that way."
    if vendor_id == "custom":
        problem = check_base_url(base_url)
        if problem:
            errors["base_url"] = problem
    elif base_url:
        errors["base_url"] = "Only a custom server has its own address."
    if method == "env":
        if not ENV_NAME.match(env):
            errors["env"] = "Use the name of an environment variable, such as OPENAI_API_KEY."
        elif "CIVITAI" in env.upper():
            # the Civitai token is only ever sent to civitai.com, never to a language model provider
            errors["env"] = "That variable holds the Civitai token, which is only sent to civitai.com. Use the provider's own key."
    elif env:
        errors["env"] = "A variable name is only used when the key comes from an environment variable."
    if errors:
        raise ConnectionInvalid(errors)
    return Connection(vendor_id, method, env, base_url.rstrip("/"))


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


def load_all(rows) -> tuple[list[Connection], list[str]]:
    """Connections from the toml's [[llm.connections]] list. A broken or repeated entry is skipped (the rest keep working); the second value says why."""
    found, problems, seen = [], [], set()
    for row in rows or []:
        try:
            c = parse(dict(row))
        except ConnectionInvalid as e:
            problems.append(f"connection '{row.get('vendor', '?') if isinstance(row, dict) else '?'}': {e}")
            continue
        if c.vendor in seen:
            problems.append(f"connection '{c.vendor}': listed twice, the first one is used")
            continue
        seen.add(c.vendor)
        found.append(c)
    return found, problems
