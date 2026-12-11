"""OpenAI Chat Completions format: OpenCode Go and Zen, DeepSeek, OpenRouter, the OpenAI API, and custom servers.

Asks for JSON the strongest way the provider allows (catalog `json`): a strict json_schema, then json_object with the schema
in the prompt, then the prompt alone. When a provider answers 400 about a field (the response format or reasoning) the request is sent
again without that field or one level weaker, and the change is remembered for that model. No temperature and no output limit are sent:
the provider's own defaults apply.

Nothing is to be kept at the provider: OpenAI is sent `store: false` (left out again if refused, like the fields above), and
OpenRouter is told to use only endpoints that collect no data, which is never left out.
"""
import re

from app.llm.errors import LlmError, http_error
from app.llm.net import GuardedHttp
from app.llm.connections import Connection
from app.llm.providers import thinking
from app.llm.providers.base import Adaptation, ChatReply, ChatRequest, drop_nulls, strict_schema, strip_thinking, token_counts, with_instruction

MAX_ATTEMPTS = 5


class ChatCompletionsBackend:
    def __init__(self, connection: Connection, http: GuardedHttp, auth, adaptation: Adaptation, session_id: str):
        self.conn, self.http, self.auth, self.adapt, self.session_id = connection, http, auth, adaptation, session_id
        self.spec = connection.spec

    @property
    def base(self) -> str:
        return (self.conn.base_url or self.spec.base_url).rstrip("/")

    # ---------- the request ----------

    def body(self, req: ChatRequest) -> dict:
        mode = self.adapt.json_mode(self.spec.json)
        messages = req.messages if mode in ("schema_strict", "schema") else with_instruction(req.messages, req.schema)
        body: dict = {"model": req.model, "messages": messages}
        if mode in ("schema_strict", "schema"):
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": req.task, "strict": mode == "schema_strict",
                                                                    "schema": strict_schema(req.schema) if mode == "schema_strict" else req.schema}}
        elif mode == "object":
            body["response_format"] = {"type": "json_object"}
        if "reasoning" not in self.adapt.dropped:
            body.update(thinking.chat_params(self.conn.provider, req.thinking))
        if self.spec.id == "openai" and "store" not in self.adapt.dropped:
            body["store"] = False
        if self.spec.id == "openrouter":
            body["provider"] = {"data_collection": "deny"}
        return body

    def headers(self) -> dict:
        extra = dict(self.spec.headers)
        if self.spec.id.startswith("opencode"):
            extra["x-opencode-session"] = self.session_id          # the OpenCode services want a stable id for the run
        return extra

    async def _post(self, body: dict):
        headers = {**await self.auth.headers(), **self.headers()}
        return await self.http.send("POST", f"{self.base}/chat/completions", hosts=self.conn.allowed_hosts, label=self.conn.label,
                                    headers=headers, json=body)

    # ---------- the call ----------

    async def complete(self, req: ChatRequest) -> ChatReply:
        if not req.model:
            raise LlmError("config", f"{self.conn.label}: no model is chosen.")
        resp = None
        for _ in range(MAX_ATTEMPTS):
            body = self.body(req)
            resp = await self._post(body)
            if resp.status_code == 401 and await self.auth.refresh():
                resp = await self._post(body)
            if resp.status_code < 400:
                return self.parse(resp)
            if self.spec.id == "openrouter" and _no_private_endpoint(resp.text):     # before _adapt: "restrictions" reads as "strict"
                raise LlmError("model", f"{self.conn.label}: this model has no endpoint that keeps no data. Pick another model.")
            if resp.status_code in (400, 422) and self._adapt(resp.text, body):
                continue
            break
        raise http_error(self.conn.label, resp.status_code, resp.text, resp.headers, signed_in=self.spec.kind == "login")

    def _adapt(self, text: str, body: dict) -> bool:
        """Change what the provider just refused. True if something was changed, so the request is worth sending again."""
        low = text.lower()
        a = self.adapt
        if "store" in body and re.search(r"\bstore\b", low):
            a.dropped.add("store")
            return True
        # The wording differs per server, e.g. OpenCode Go: "'required' is required to be supplied and to be an array including every key
        # in properties" (a strict schema there must list every field as required).
        if any(w in low for w in ("response_format", "json_schema", "json_object", "structured output", "schema", "'required'",
                                  "additionalproperties", "strict")) and a.step_down(self.spec.json):
            return True
        if any(w in low for w in ("reasoning", "thinking")) and "reasoning" not in a.dropped and any(k in body for k in ("reasoning", "reasoning_effort", "thinking")):
            a.dropped.add("reasoning")
            return True
        return False

    # ---------- the answer ----------

    def parse(self, resp) -> ChatReply:
        try:
            data = resp.json()
            choice = data["choices"][0]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LlmError("server", f"{self.conn.label} sent an answer the app can't read.") from None
        message = choice.get("message") or {}
        if message.get("refusal") or choice.get("finish_reason") == "content_filter":
            raise LlmError("refused", f"{self.conn.label} declined to answer this request.")
        content = message.get("content") or ""
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        finish = "length" if choice.get("finish_reason") == "length" else "stop"
        return ChatReply(drop_nulls(strip_thinking(content)), finish, token_counts(data.get("usage"), "prompt_tokens", "completion_tokens"))


def _no_private_endpoint(text: str) -> bool:
    """OpenRouter's answer when no endpoint of the model passes `data_collection: deny`: "No endpoints ... data policy" (404), or
    the documented 503 "no available model provider that meets your routing requirements"."""
    low = text.lower()
    return "data policy" in low or "routing requirements" in low


def model_ids(data: dict, provider_id: str) -> list[dict]:
    """The models of a GET /models answer: [{"id", "name"}], plus `"reasoning": bool` where the list itself says (OpenRouter's
    `supported_parameters`). The OpenAI list also holds embedding, image and audio models: left out."""
    rows = data.get("data") if isinstance(data, dict) else None
    out = []
    for row in rows or []:
        mid = row.get("id") if isinstance(row, dict) else None
        if not isinstance(mid, str):
            continue
        if provider_id == "openai" and any(w in mid for w in ("embedding", "whisper", "tts", "dall-e", "moderation", "davinci", "babbage", "image", "audio", "realtime", "transcribe", "search", "sora")):
            continue
        model = {"id": mid, "name": row.get("name") or mid}
        if provider_id == "openrouter" and isinstance(row.get("supported_parameters"), list):
            model["reasoning"] = "reasoning" in row["supported_parameters"]
        out.append(model)
    return sorted(out, key=lambda m: m["id"])
