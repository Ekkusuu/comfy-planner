"""What every backend shares: the request/reply types, asking for JSON, and where the credentials come from."""
import json
import re
from dataclasses import dataclass, field

from app.llm.errors import LlmError
from app.llm.connections import Connection
from app.llm.secrets import SecretError, user_env


@dataclass
class ChatRequest:
    """One LLM call, in provider-neutral form. `messages` are {"role": system|user|assistant, "content": text}."""
    task: str
    messages: list[dict]
    schema: dict
    model: str
    thinking: str = ""          # a level in the provider's own words; "" sends nothing, so the provider's default applies


@dataclass
class ChatReply:
    text: str
    finish: str = "stop"        # "length" when the reply was cut off
    tokens: dict = field(default_factory=dict)      # {"in": n, "out": n} as far as the provider says; for the log


def token_counts(usage, sent: str, received: str) -> dict:
    """The token counts of a provider's usage block, whose two keys are named `sent` and `received`."""
    usage = usage if isinstance(usage, dict) else {}
    return {name: usage[key] for name, key in (("in", sent), ("out", received)) if isinstance(usage.get(key), int)}


def schema_instruction(schema: dict) -> str:
    """Added to the system message when the provider cannot be made to follow the schema itself."""
    return ("Reply with one JSON object only, no other text and no code fence. It must follow this JSON Schema exactly:\n"
            + json.dumps(schema, ensure_ascii=False))


def with_instruction(messages: list[dict], schema: dict) -> list[dict]:
    """A copy of `messages` whose system message also carries the schema."""
    out = [dict(m) for m in messages]
    note = schema_instruction(schema)
    if out and out[0]["role"] == "system":
        out[0]["content"] = f"{out[0]['content']}\n\n{note}"
    else:
        out.insert(0, {"role": "system", "content": note})
    return out


def strict_schema(schema: dict) -> dict:
    """A copy of `schema` that OpenAI-style strict mode accepts: there, every object must list all its properties as required and
    forbid extra ones. A property that was optional becomes required but may be null; `drop_nulls` removes those nulls again."""
    schema = json.loads(json.dumps(schema))

    def walk(node):
        if isinstance(node, dict):
            props = node.get("properties")
            if isinstance(props, dict):
                required = list(node.get("required") or [])
                for name, prop in props.items():
                    if name not in required:
                        props[name] = {"anyOf": [prop, {"type": "null"}]}
                        required.append(name)
                node["required"] = required
                node["additionalProperties"] = False
            for item in node.values():
                walk(item)
        elif isinstance(node, list):
            for item in node:
                walk(item)
    walk(schema)
    return schema


def drop_nulls(text: str) -> str:
    """The reply with every null-valued key removed (see strict_schema), so a field the model left out reads as left out.
    The app's own schemas never allow null otherwise. Text that isn't JSON is returned as is."""
    try:
        data = json.loads(text)
    except ValueError:
        return text

    def clean(v):
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items() if x is not None}
        if isinstance(v, list):
            return [clean(x) for x in v]
        return v
    return json.dumps(clean(data), ensure_ascii=False)


def split_system(messages: list[dict]) -> tuple[str, list[dict]]:
    """(the system text, the other messages)."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    return system, [m for m in messages if m["role"] != "system"]


def strip_thinking(text: str) -> str:
    """Some servers put the model's reasoning inside the reply as <think>...</think>."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


class Adaptation:
    """What one connection+model has taught us about its provider: how far down the JSON ladder it is, and whether it rejected the
    reasoning field. Kept in memory for the life of the app."""

    def __init__(self):
        self.level = 0
        self.dropped: set[str] = set()

    def json_mode(self, levels: tuple) -> str:
        return levels[min(self.level, len(levels) - 1)]

    def step_down(self, levels: tuple) -> bool:
        if self.level + 1 < len(levels):
            self.level += 1
            return True
        return False


class KeyAuth:
    """An API key: `key` when one was just typed and is being checked, else the one stored encrypted for the connection, else the one in
    its environment variable."""

    def __init__(self, connection: Connection, store, key: str | None = None):
        self.connection, self.store, self._given = connection, store, key

    def key(self) -> str | None:
        if self._given:
            return self._given
        c = self.connection
        if c.method == "env":
            if not c.env or "CIVITAI" in c.env.upper():     # the Civitai token never goes to an LLM provider (also checked when connecting)
                return None
            return user_env(c.env)
        try:
            saved = self.store.load(c.secret_name)
        except SecretError as e:
            raise LlmError("config", f"{c.label}: {e} Connect it again in Settings.") from None
        return saved.get("api_key") if saved else None

    async def headers(self) -> dict:
        key = self.key()
        c = self.connection
        if not key and c.vendor == "custom":
            return {}               # a server on this PC may need no key
        if not key:
            if c.method == "env":
                raise LlmError("login", f"{c.label}: the environment variable {c.env} is empty or not set (it is read from the Windows user environment).")
            raise LlmError("login", f"No API key for {c.label}. Connect it in Settings.")
        if c.spec.key_header == "x-goog-api-key":
            return {"x-goog-api-key": key}
        return {"Authorization": f"Bearer {key}"}

    async def refresh(self) -> bool:
        return False        # a rejected key stays rejected


class LoginAuth:
    """A subscription login, refreshed by the login manager (auth/manager.py)."""

    def __init__(self, provider_id: str, logins):
        self.provider_id, self.logins = provider_id, logins
        self._used = ""

    async def credentials(self):
        creds = await self.logins.credentials(self.provider_id)
        self._used = creds.access
        return creds

    async def headers(self) -> dict:
        return {"Authorization": f"Bearer {(await self.credentials()).access}"}

    async def refresh(self) -> bool:
        """After a 401: get a new access token once. False when the login can't be refreshed."""
        try:
            await self.logins.force_refresh(self.provider_id, stale=self._used)
            return True
        except LlmError:
            return False
