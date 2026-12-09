"""models.dev: the public catalogue of models that opencode uses too, kept as a small file on disk for a day.

What it gives this app: whether a model can reason and which reasoning controls it has (`reasoning_options`: effort values, an on/off
toggle, a token budget). Nothing else is used. It is a plain GET of https://models.dev/api.json on its own allowlisted host: no key, no
login, no header of ours, nothing about the user goes with it, and a redirect to another host is refused (app/llm/net.py).
When it can't be fetched the last copy on disk is used however old it is, and without any copy the model's name is the guide
(providers/thinking.py).
"""
import json
import logging
import time
from pathlib import Path

from app.llm.errors import LlmError

log = logging.getLogger("llm")

URL = "https://models.dev/api.json"
HOSTS = frozenset({"models.dev"})
TTL = 24 * 3600            # a copy younger than this is used without asking again
RETRY = 300                # seconds to wait before asking again after a failed attempt
# models.dev provider id for each provider of the catalogue (providers/catalog.py); the others have no entry in it
SOURCES = {"openai": "openai", "chatgpt": "openai", "gemini": "google", "gemini-login": "google", "deepseek": "deepseek",
           "opencode-go": "opencode-go", "opencode-zen": "opencode", "openrouter": "openrouter"}


def slim(data: dict) -> dict:
    """{models.dev provider: {model id: {"reasoning": bool, "options": [...]}}}, only for the providers used here."""
    wanted = set(SOURCES.values())
    out: dict = {}
    for source, entry in (data.items() if isinstance(data, dict) else ()):
        if source not in wanted or not isinstance(entry, dict):
            continue
        models = {}
        for mid, m in (entry.get("models") or {}).items():
            if isinstance(m, dict):
                options = [o for o in (m.get("reasoning_options") or []) if isinstance(o, dict) and isinstance(o.get("type"), str)]
                models[mid] = {"reasoning": bool(m.get("reasoning")), "options": options}
        out[source] = models
    return out


def find(catalogue: dict | None, provider_id: str, model_id: str) -> dict | None:
    """{"reasoning", "options"} of a model, or None when there is no catalogue or it has no such model for this provider."""
    source = SOURCES.get(provider_id)
    return (catalogue or {}).get(source, {}).get(model_id) if source else None


class ModelsDev:
    def __init__(self, http, cache_file: Path, clock=time.time):
        self.http, self.file, self.clock = http, Path(cache_file), clock
        self._data: dict | None = None
        self._fetched = 0.0
        self._failed = 0.0

    def _read(self) -> bool:
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            self._data, self._fetched = saved["models"], float(saved["fetched"])
            return True
        except (OSError, ValueError, KeyError, TypeError):
            return False

    async def catalogue(self) -> dict | None:
        """The slim catalogue, fetched at most once a day; the copy on disk when it can't be fetched; None when there is neither."""
        now = self.clock()
        if self._data is None:
            self._read()
        if self._data is not None and now - self._fetched < TTL:
            return self._data
        if self._failed and now - self._failed < RETRY:
            return self._data
        try:
            resp = await self.http.send("GET", URL, hosts=HOSTS, label="models.dev", timeout=30)
            if resp.status_code >= 400:
                raise LlmError("server", f"models.dev answered HTTP {resp.status_code}.")
            data = slim(resp.json())
            if not data:
                raise ValueError("no models in the answer")
        except (LlmError, ValueError) as e:
            self._failed = now
            log.info("models.dev could not be read (%s); %s", e, "the copy on disk is used" if self._data else "model names are the guide")
            return self._data
        self._data, self._fetched, self._failed = data, now, 0.0
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps({"fetched": now, "models": data}, separators=(",", ":")), encoding="utf-8")
        except OSError:
            log.info("the models.dev copy could not be written to %s", self.file)
        return self._data
