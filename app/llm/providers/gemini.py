"""Google's native generateContent: a Gemini API key, or a Google login through Gemini Code Assist (the Gemini CLI's service).

Both send the same request. The login wraps it: POST cloudcode-pa.googleapis.com/v1internal:generateContent with
{project, model, user_prompt_id, request: <the same request>} and answers {response: <the same answer>}.
With an API key the request also carries `store: false`, so Google does not keep it in the project's logs.
JSON: generationConfig.responseMimeType "application/json" plus responseSchema, which makes Google keep to the schema. responseSchema takes
an OpenAPI subset, so keys it doesn't know are dropped (`openapi_schema`); the whole schema is also in the system prompt, and the
app's own validation still runs on the answer.
"""
import re
import uuid

from app.llm.errors import LlmError, http_error
from app.llm.net import GuardedHttp
from app.llm.connections import Connection
from app.llm.providers import thinking
from app.llm.providers.base import Adaptation, ChatReply, ChatRequest, split_system, token_counts, with_instruction
from app.version import __version__

MODEL_OK = re.compile(r"^[A-Za-z0-9._-]+$")
REFUSED = {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY", "LANGUAGE"}
SCHEMA_KEYS = {"type", "format", "description", "nullable", "enum", "items", "properties", "required", "minItems", "maxItems",
               "minimum", "maximum", "anyOf", "title", "propertyOrdering"}


def openapi_schema(node):
    """A JSON Schema reduced to the keys Google's responseSchema understands."""
    if isinstance(node, list):
        return [openapi_schema(n) for n in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "properties" and isinstance(value, dict):
            out[key] = {name: openapi_schema(prop) for name, prop in value.items()}      # property names are never filtered
        elif key in SCHEMA_KEYS:
            out[key] = openapi_schema(value) if key in ("items", "anyOf") else value
    return out


def user_agent(model: str) -> str:
    return f"GeminiCLI/0.1.0/{model} (win32; x64) ComfyPlanner/{__version__}"      # the Code Assist service expects a Gemini CLI style agent


class GeminiBackend:
    def __init__(self, connection: Connection, http: GuardedHttp, auth, adaptation: Adaptation, logins=None):
        self.conn, self.http, self.auth, self.adapt, self.logins = connection, http, auth, adaptation, logins
        self.spec = connection.spec
        self.code_assist = connection.provider == "gemini-login"

    def inner(self, req: ChatRequest) -> dict:
        mode = self.adapt.json_mode(self.spec.json)
        system, rest = split_system(with_instruction(req.messages, req.schema))
        gen: dict = {"responseMimeType": "application/json"}
        if mode == "native":
            gen["responseSchema"] = openapi_schema(req.schema)
        config = None if "reasoning" in self.adapt.dropped else thinking.gemini_thinking(req.model, req.thinking)
        if config:
            gen["thinkingConfig"] = config
        return {"contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in rest],
                "systemInstruction": {"parts": [{"text": system}]}, "generationConfig": gen}

    async def _post(self, req: ChatRequest, inner: dict):
        model = req.model.removeprefix("models/")
        if self.code_assist:
            creds = await self.auth.credentials()
            project = creds.project_id or (await self.logins.ensure_project(self.conn.provider)).project_id
            url = f"{self.spec.base_url}/v1internal:generateContent"
            body = {"project": project, "model": model, "user_prompt_id": uuid.uuid4().hex, "request": inner}
            headers = {"Authorization": f"Bearer {creds.access}", "User-Agent": user_agent(model), "x-activity-request-id": uuid.uuid4().hex}
        else:
            url = f"{self.spec.base_url}/models/{model}:generateContent"
            # REST reference, GenerateContentRequest.store (https://ai.google.dev/api/generate-content): "Optional. Configures the
            # logging behavior for a given request. If set, it takes precedence over the project-level logging config."
            body, headers = {**inner, "store": False}, await self.auth.headers()
        return await self.http.send("POST", url, hosts=self.conn.allowed_hosts, label=self.conn.label, headers=headers, json=body)

    async def complete(self, req: ChatRequest) -> ChatReply:
        if not req.model:
            raise LlmError("config", f"{self.conn.label}: no model is chosen.")
        if not MODEL_OK.match(req.model.removeprefix("models/")):
            raise LlmError("config", f"{self.conn.label}: '{req.model[:40]}' is not a valid model name.")
        resp = None
        for _ in range(5):
            inner = self.inner(req)
            resp = await self._post(req, inner)
            if resp.status_code == 401 and await self.auth.refresh():
                resp = await self._post(req, inner)
            if resp.status_code < 400:
                return self.parse(resp)
            if resp.status_code == 400 and self._adapt(resp.text, inner):
                continue
            break
        raise http_error(self.conn.label, resp.status_code, resp.text, resp.headers, signed_in=self.code_assist)

    def _adapt(self, text: str, inner: dict) -> bool:
        low = text.lower()
        gen = inner["generationConfig"]
        if any(w in low for w in ("schema", "response_mime", "responsemime")) and self.adapt.step_down(self.spec.json):
            return True
        if any(w in low for w in ("thinking", "thought")) and "thinkingConfig" in gen and "reasoning" not in self.adapt.dropped:
            self.adapt.dropped.add("reasoning")
            return True
        return False

    def parse(self, resp) -> ChatReply:
        try:
            data = resp.json()
            data = data.get("response", data)
        except (ValueError, AttributeError):
            raise LlmError("server", f"{self.conn.label} sent an answer the app can't read.") from None
        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise LlmError("refused", f"{self.conn.label} declined to answer this request ({data['promptFeedback']['blockReason']}).")
        candidates = data.get("candidates") or []
        if not candidates:
            raise LlmError("refused", f"{self.conn.label} sent no answer for this request.")
        cand = candidates[0]
        reason = cand.get("finishReason") or ""
        if reason in REFUSED:
            raise LlmError("refused", f"{self.conn.label} declined to answer this request ({reason}).")
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        return ChatReply(text, "length" if reason == "MAX_TOKENS" else "stop",
                         token_counts(data.get("usageMetadata"), "promptTokenCount", "candidatesTokenCount"))


def model_ids(data: dict) -> list[dict]:
    """The models of Google's list that can generate text: [{"id", "name", "reasoning"}] (`reasoning` is the list's own `thinking` flag, when it has one)."""
    out = []
    for row in (data.get("models") if isinstance(data, dict) else None) or []:
        name = row.get("name", "") if isinstance(row, dict) else ""
        if name.startswith("models/") and "generateContent" in (row.get("supportedGenerationMethods") or ["generateContent"]):
            model = {"id": name.removeprefix("models/"), "name": row.get("displayName") or name.removeprefix("models/")}
            if isinstance(row.get("thinking"), bool):
                model["reasoning"] = row["thinking"]
            out.append(model)
    return sorted(out, key=lambda m: m["id"])
