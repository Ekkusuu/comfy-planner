"""LlmRuntime: everything the app needs to talk to a provider, built once. The secret store, the guarded HTTP client, the sign-ins,
the model lists, and the backend that fits a profile. LlmClient (client.py) asks it for the backend of the active profile on every call,
so changing the active profile needs no restart."""
import asyncio
import time
import uuid

from app.llm.auth import chatgpt, google
from app.llm.auth.manager import LoginManager
from app.llm.errors import LlmError
from app.llm.net import GuardedHttp
from app.llm.profiles import Profile
from app.llm.providers.base import Adaptation, ChatRequest, KeyAuth, LoginAuth
from app.llm.providers.chat_completions import ChatCompletionsBackend
from app.llm.providers.gemini import GeminiBackend
from app.llm.providers.models import ModelLists
from app.llm.providers.responses import ResponsesBackend
from app.llm.secrets import SecretStore, redact

TEST_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["ok"], "properties": {"ok": {"type": "boolean"}}}


class LlmRuntime:
    def __init__(self, config, transport=None, store: SecretStore | None = None, opener=None, sleep=asyncio.sleep, clock=time.time):
        self.config = config
        self.http = GuardedHttp(transport)
        self.store = store or SecretStore(config.data_dir / "credentials")
        flows = {"chatgpt": chatgpt.ChatGptFlow(self.store, clock), "chatgpt-codex": chatgpt.CodexFlow(clock), "gemini-login": google.GeminiFlow(clock, sleep)}
        self.logins = LoginManager(self.store, self.http, flows, opener, clock)
        self.models = ModelLists(self.http, self.auth_for, self.logins, config)
        self._adaptations: dict[tuple, Adaptation] = {}
        self.session_id = str(uuid.uuid4())         # one id for this run of the app; the OpenCode and ChatGPT services want a stable one

    async def close(self):
        await self.logins.close()
        await self.http.close()

    def auth_for(self, profile: Profile):
        return LoginAuth(profile.provider, self.logins) if profile.spec.kind == "login" else KeyAuth(profile, self.store)

    def backend(self, profile: Profile):
        """The object that makes calls for this (remote) profile."""
        spec = profile.spec
        adapt = self._adaptations.setdefault((profile.id, profile.provider, profile.model, profile.base_url), Adaptation())
        auth = self.auth_for(profile)
        if spec.api == "responses":
            return ResponsesBackend(profile, self.http, auth, adapt, self.session_id)
        if spec.api == "gemini":
            return GeminiBackend(profile, self.http, auth, adapt, self.logins)
        return ChatCompletionsBackend(profile, self.http, auth, adapt, self.session_id)

    def forget(self, profile_id: str):
        """A profile's key, address or model changed: drop what was learned about it and its cached model list."""
        for key in [k for k in self._adaptations if k[0] == profile_id]:
            del self._adaptations[key]
        self.models.invalidate(profile_id)

    async def test(self, profile: Profile) -> dict:
        """One tiny call through the profile. Always an answer, never an exception: {"ok", "message", "kind", "seconds"}."""
        started = time.monotonic()
        if profile.is_local:
            cfg = self.config
            found = cfg.llm_binary.is_file() and cfg.llm_models.get(cfg.llm_model) is not None and cfg.llm_models[cfg.llm_model].is_file()
            return {"ok": found, "kind": None if found else "config", "seconds": 0.0,
                    "message": "llama-server and the model file are in place (not started: this check never loads the model)." if found
                    else "llama-server or the model file was not found. Check the paths in Settings."}
        request = ChatRequest("connection_test", [{"role": "system", "content": "You are a connection test."},
                                                  {"role": "user", "content": 'Reply with the JSON object {"ok": true}.'}],
                              TEST_SCHEMA, profile.model, profile.thinking, profile.temperature, profile.max_tokens)
        try:
            reply = await self.backend(profile).complete(request)
        except LlmError as e:
            return {"ok": False, "kind": e.kind, "message": e.message, "seconds": round(time.monotonic() - started, 1)}
        return {"ok": True, "kind": None, "seconds": round(time.monotonic() - started, 1),
                "message": f"{profile.label} answered: {redact(reply.text.strip())[:120]}"}
