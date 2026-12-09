"""OpenAI Chat Completions format: OpenCode Go and Zen, DeepSeek, OpenRouter, the OpenAI API, and custom servers.

Asks for JSON the strongest way the provider allows (catalog `json`): a strict json_schema, then json_object with the schema
in the prompt, then the prompt alone. When a provider answers 400 about a field (the response format, reasoning, temperature, the
token limit) the request is sent again without that field or one level weaker, and the change is remembered for that model.
"""

from app.llm.errors import LlmError, http_error
from app.llm.net import GuardedHttp
from app.llm.profiles import Profile
from app.llm.providers import thinking
from app.llm.providers.base import Adaptation, ChatReply, ChatRequest, strip_thinking, with_instruction

MAX_ATTEMPTS = 5


class ChatCompletionsBackend:
    def __init__(self, profile: Profile, http: GuardedHttp, auth, adaptation: Adaptation, session_id: str):
        self.profile, self.http, self.auth, self.adapt, self.session_id = profile, http, auth, adaptation, session_id
        self.spec = profile.spec

    @property
    def base(self) -> str:
        return (self.profile.base_url or self.spec.base_url).rstrip("/")

    # ---------- the request ----------

    def body(self, req: ChatRequest) -> dict:
        mode = self.adapt.json_mode(self.spec.json)
        messages = req.messages if mode in ("schema_strict", "schema") else with_instruction(req.messages, req.schema)
        body: dict = {"model": req.model, "messages": messages}
        if mode in ("schema_strict", "schema"):
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": req.task, "strict": mode == "schema_strict", "schema": req.schema}}
        elif mode == "object":
            body["response_format"] = {"type": "json_object"}
        if req.temperature is not None and "temperature" not in self.adapt.dropped:
            body["temperature"] = req.temperature
        if req.max_tokens is not None and "max_tokens" not in self.adapt.dropped:
            default = "max_completion_tokens" if self.profile.provider == "openai" else "max_tokens"
            body[self.adapt.token_field or default] = req.max_tokens
        if "reasoning" not in self.adapt.dropped:
            body.update(thinking.chat_params(self.profile.provider, req.model, req.thinking))
        return body

    def headers(self) -> dict:
        extra = dict(self.spec.headers)
        if self.spec.id.startswith("opencode"):
            extra["x-opencode-session"] = self.session_id          # the OpenCode services want a stable id for the run
        return extra

    async def _post(self, body: dict):
        headers = {**await self.auth.headers(), **self.headers()}
        return await self.http.send("POST", f"{self.base}/chat/completions", hosts=self.profile.allowed_hosts, label=self.profile.name,
                                    headers=headers, json=body)

    # ---------- the call ----------

    async def complete(self, req: ChatRequest) -> ChatReply:
        if not req.model:
            raise LlmError("config", f"{self.profile.name}: choose a model in this profile.")
        resp = None
        for _ in range(MAX_ATTEMPTS):
            body = self.body(req)
            resp = await self._post(body)
            if resp.status_code == 401 and await self.auth.refresh():
                resp = await self._post(body)
            if resp.status_code < 400:
                return self.parse(resp)
            if resp.status_code in (400, 422) and self._adapt(resp.text, body):
                continue
            break
        raise http_error(self.profile.name, resp.status_code, resp.text, resp.headers, signed_in=self.spec.kind == "login")

    def _adapt(self, text: str, body: dict) -> bool:
        """Change what the provider just refused. True if something was changed, so the request is worth sending again."""
        low = text.lower()
        a = self.adapt
        if any(w in low for w in ("response_format", "json_schema", "json_object", "structured output")) and a.step_down(self.spec.json):
            return True
        if any(w in low for w in ("reasoning", "thinking")) and "reasoning" not in a.dropped and any(k in body for k in ("reasoning", "reasoning_effort", "thinking")):
            a.dropped.add("reasoning")
            return True
        if "temperature" in low and "temperature" in body:
            a.dropped.add("temperature")
            return True
        if "max_tokens" in low or "max_completion_tokens" in low:
            used = next((k for k in ("max_tokens", "max_completion_tokens") if k in body), None)
            if used is None:
                return False
            if a.token_field is None:
                a.token_field = "max_tokens" if used == "max_completion_tokens" else "max_completion_tokens"
            else:
                a.dropped.add("max_tokens")
            return True
        return False

    # ---------- the answer ----------

    def parse(self, resp) -> ChatReply:
        try:
            choice = resp.json()["choices"][0]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LlmError("server", f"{self.profile.name} sent an answer the app can't read.") from None
        message = choice.get("message") or {}
        if message.get("refusal") or choice.get("finish_reason") == "content_filter":
            raise LlmError("refused", f"{self.profile.name} declined to answer this request.")
        content = message.get("content") or ""
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        finish = "length" if choice.get("finish_reason") == "length" else "stop"
        return ChatReply(strip_thinking(content), finish)


def model_ids(data: dict, provider_id: str) -> list[dict]:
    """The models of a GET /models answer: [{"id", "name"}]. The OpenAI list also holds embedding, image and audio models: left out."""
    rows = data.get("data") if isinstance(data, dict) else None
    out = []
    for row in rows or []:
        mid = row.get("id") if isinstance(row, dict) else None
        if not isinstance(mid, str):
            continue
        if provider_id == "openai" and any(w in mid for w in ("embedding", "whisper", "tts", "dall-e", "moderation", "davinci", "babbage", "image", "audio", "realtime", "transcribe", "search", "sora")):
            continue
        out.append({"id": mid, "name": row.get("name") or mid})
    return sorted(out, key=lambda m: m["id"])
