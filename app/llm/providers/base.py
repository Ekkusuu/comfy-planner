"""What every backend shares: the request/reply types, asking for JSON, and where the credentials come from."""
import json
import re
from dataclasses import dataclass

from app.llm.errors import LlmError
from app.llm.profiles import Profile
from app.llm.secrets import SecretError, user_env


@dataclass
class ChatRequest:
    """One LLM call, in provider-neutral form. `messages` are {"role": system|user|assistant, "content": text}."""
    task: str
    messages: list[dict]
    schema: dict
    model: str
    thinking: str = "off"
    temperature: float | None = None
    max_tokens: int | None = None


@dataclass
class ChatReply:
    text: str
    finish: str = "stop"        # "length" when the reply was cut off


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


def split_system(messages: list[dict]) -> tuple[str, list[dict]]:
    """(the system text, the other messages)."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    return system, [m for m in messages if m["role"] != "system"]


def strip_thinking(text: str) -> str:
    """Some servers put the model's reasoning inside the reply as <think>...</think>."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


class Adaptation:
    """What one profile+model has taught us about its provider: how far down the JSON ladder it is, and which optional
    request fields it rejected. Kept in memory for the life of the app."""

    def __init__(self):
        self.level = 0
        self.dropped: set[str] = set()
        self.token_field: str | None = None

    def json_mode(self, levels: tuple) -> str:
        return levels[min(self.level, len(levels) - 1)]

    def step_down(self, levels: tuple) -> bool:
        if self.level + 1 < len(levels):
            self.level += 1
            return True
        return False


class KeyAuth:
    """An API key: the one stored encrypted for the profile, else the one in its environment variable."""

    def __init__(self, profile: Profile, store):
        self.profile, self.store = profile, store

    def key(self) -> str | None:
        try:
            saved = self.store.load(self.profile.secret_name)
        except SecretError as e:
            raise LlmError("config", f"{self.profile.name}: {e} Enter the key again in Settings.") from None
        if saved and saved.get("api_key"):
            return saved["api_key"]
        env = self.profile.api_key_env
        if not env or "CIVITAI" in env.upper():     # the Civitai token never goes to an LLM provider (also checked when saving)
            return None
        return user_env(env)

    async def headers(self) -> dict:
        key = self.key()
        if not key and self.profile.provider == "custom":
            return {}               # a server on this PC may need no key
        if not key:
            where = f"the environment variable {self.profile.api_key_env}" if self.profile.api_key_env else "Settings"
            raise LlmError("login", f"No API key for {self.profile.name}. Enter one in Settings, or set {where}." if not self.profile.api_key_env
                           else f"{self.profile.name}: {where} is empty or not set (it is read from the Windows user environment).")
        if self.profile.spec.key_header == "x-goog-api-key":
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
