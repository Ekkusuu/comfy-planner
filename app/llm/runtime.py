"""LlmRuntime: everything the app needs to talk to a provider, built once. The secret store, the guarded HTTP client, the sign-ins,
the model lists (with the public models.dev catalogue behind their thinking levels), and the backend that fits a connection.
LlmClient (client.py) asks it for the backend of the active connection on every call, so switching the model needs no restart."""
import asyncio
import time
import uuid

from app.llm.auth import chatgpt, google
from app.llm.auth.manager import LoginManager
from app.llm.connections import Connection
from app.llm.net import GuardedHttp
from app.llm.providers import modelsdev
from app.llm.providers.base import Adaptation, KeyAuth, LoginAuth
from app.llm.providers.chat_completions import ChatCompletionsBackend
from app.llm.providers.gemini import GeminiBackend
from app.llm.providers.models import ModelLists
from app.llm.providers.responses import ResponsesBackend
from app.llm.secrets import SecretStore


class LlmRuntime:
    def __init__(self, config, transport=None, store: SecretStore | None = None, opener=None, sleep=asyncio.sleep, clock=time.time):
        self.config = config
        self.http = GuardedHttp(transport)
        self.store = store or SecretStore(config.data_dir / "credentials")
        flows = {"chatgpt": chatgpt.ChatGptFlow(self.store, clock), "chatgpt-codex": chatgpt.CodexFlow(clock), "gemini-login": google.GeminiFlow(clock, sleep)}
        self.logins = LoginManager(self.store, self.http, flows, opener, clock)
        self.modelsdev = modelsdev.ModelsDev(self.http, config.data_dir / "cache" / "models-dev.json", clock)
        self.models = ModelLists(self.http, self.auth_for, self.logins, config, self.modelsdev)
        self._adaptations: dict[tuple, Adaptation] = {}
        self.session_id = str(uuid.uuid4())         # one id for this run of the app; the OpenCode and ChatGPT services want a stable id

    async def close(self):
        await self.logins.close()
        await self.http.close()

    def auth_for(self, conn: Connection, key: str | None = None):
        """The credentials of a connection. `key` is an API key that is being checked and is not saved yet."""
        return LoginAuth(conn.provider, self.logins) if conn.spec.kind == "login" else KeyAuth(conn, self.store, key)

    def backend(self, conn: Connection, model: str = ""):
        """The object that makes calls for this connection (and what has been learned about this model of it)."""
        spec = conn.spec
        adapt = self._adaptations.setdefault((conn.vendor, conn.provider, conn.base_url, model), Adaptation())
        auth = self.auth_for(conn)
        if spec.api == "responses":
            return ResponsesBackend(conn, self.http, auth, adapt, self.session_id)
        if spec.api == "gemini":
            return GeminiBackend(conn, self.http, auth, adapt, self.logins)
        return ChatCompletionsBackend(conn, self.http, auth, adapt, self.session_id)

    def forget(self, vendor: str):
        """A connection's key, address or sign-in changed: drop what was learned about it and its cached model list."""
        for key in [k for k in self._adaptations if k[0] == vendor]:
            del self._adaptations[key]
        self.models.invalidate(vendor)
