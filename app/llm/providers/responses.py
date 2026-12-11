"""The OpenAI Responses API, for a ChatGPT subscription login (both the current "Sign in with ChatGPT" and the older Codex login).

POST {base}/responses with store false and stream true; the answer is a stream of server-sent events that is read here into one
text. JSON: a json_schema text format (the OpenAI API honours it), or a forced function call whose arguments are the answer
(what the Codex backend is known to accept); the weaker of the two is tried when the stronger is refused (catalog `json`).
No output-token limit and no temperature are sent (the ChatGPT backend rejects them); a reasoning effort only when one is chosen.
"""
import json
import uuid

from app.llm.errors import LlmError, http_error
from app.llm.net import GuardedHttp
from app.llm.connections import Connection
from app.llm.providers import thinking
from app.llm.providers.base import Adaptation, ChatReply, ChatRequest, drop_nulls, split_system, strict_schema, token_counts, with_instruction


class ResponsesBackend:
    def __init__(self, connection: Connection, http: GuardedHttp, auth, adaptation: Adaptation, session_id: str):
        self.conn, self.http, self.auth, self.adapt = connection, http, auth, adaptation
        self.spec = connection.spec
        self.legacy = connection.provider == "chatgpt-codex"
        self.session_id = session_id

    # ---------- the request ----------

    def body(self, req: ChatRequest) -> dict:
        mode = self.adapt.json_mode(self.spec.json)
        messages = req.messages if mode != "prompt" else with_instruction(req.messages, req.schema)
        system, rest = split_system(messages)
        body: dict = {
            "model": req.model, "instructions": system or "Follow the user's request.",
            "input": [{"type": "message", "role": m["role"], "content": [{"type": "output_text" if m["role"] == "assistant" else "input_text", "text": m["content"]}]}
                      for m in rest],
            "store": False, "stream": True, "include": ["reasoning.encrypted_content"]}
        effort = thinking.responses_effort(req.thinking)
        if effort and "reasoning" not in self.adapt.dropped:
            body["reasoning"] = {"effort": effort}
        if mode == "schema":
            body["text"] = {"format": {"type": "json_schema", "name": req.task, "strict": True, "schema": strict_schema(req.schema)}}
        elif mode == "tool":
            body["tools"] = [{"type": "function", "name": req.task, "description": "Give the answer.", "parameters": req.schema, "strict": False}]
            body["tool_choice"] = {"type": "function", "name": req.task}
        return body

    async def headers(self) -> dict:
        creds = await self.auth.credentials()
        headers = {"Authorization": f"Bearer {creds.access}", "Accept": "text/event-stream", "session-id": self.session_id,
                   "thread-id": self.session_id, "x-client-request-id": self.session_id}
        if self.legacy:
            headers.update({"OpenAI-Beta": "responses=experimental", "originator": "comfy_planner"})
            if creds.account_id:
                headers["chatgpt-account-id"] = creds.account_id
        return headers

    async def _post(self, body: dict):
        return await self.http.send("POST", f"{self.spec.base_url}/responses", hosts=self.conn.allowed_hosts, label=self.conn.label,
                                    headers=await self.headers(), json=body, stream=True)

    # ---------- the call ----------

    async def complete(self, req: ChatRequest) -> ChatReply:
        if not req.model:
            raise LlmError("config", f"{self.conn.label}: no model is chosen.")
        resp = None
        for _ in range(5):
            body = self.body(req)
            resp = await self._post(body)
            try:
                if resp.status_code == 401 and await self.auth.refresh():
                    await resp.aclose()
                    resp = await self._post(body)
                if resp.status_code < 400:
                    return await self.read(resp)
                text = (await resp.aread()).decode("utf-8", "replace")
            finally:
                await resp.aclose()
            if resp.status_code == 400 and self._adapt(text, body):
                continue
            break
        raise http_error(self.conn.label, resp.status_code, text, resp.headers, signed_in=True)

    def _adapt(self, text: str, body: dict) -> bool:
        low = text.lower()
        if any(w in low for w in ("text.format", "json_schema", "schema", "tool", "function")) and self.adapt.step_down(self.spec.json):
            return True
        if "reasoning" in low and "reasoning" in body and "reasoning" not in self.adapt.dropped:
            self.adapt.dropped.add("reasoning")
            return True
        return False

    # ---------- the answer: server-sent events ----------

    async def read(self, resp) -> ChatReply:
        text, args, finish, refusal, tokens = [], None, "stop", False, {}
        async for event in events(resp):
            kind = event.get("type", "")
            if kind in ("response.completed", "response.incomplete"):
                tokens = token_counts((event.get("response") or {}).get("usage"), "input_tokens", "output_tokens")
            if kind == "response.output_text.delta":
                text.append(event.get("delta", ""))
            elif kind == "response.function_call_arguments.done":
                args = event.get("arguments")
            elif kind in ("response.refusal.delta", "response.refusal.done"):
                refusal = True
            elif kind == "response.output_item.done":
                item = event.get("item") or {}
                if item.get("type") == "function_call" and item.get("arguments"):
                    args = item["arguments"]
                for part in item.get("content") or []:
                    if part.get("type") == "refusal":
                        refusal = True
                    elif part.get("type") == "output_text" and not text:
                        text.append(part.get("text", ""))
            elif kind == "response.incomplete":
                reason = ((event.get("response") or {}).get("incomplete_details") or {}).get("reason")
                if reason == "content_filter":
                    refusal = True
                finish = "length" if reason == "max_output_tokens" else finish
            elif kind in ("response.failed", "error"):
                raise self.stream_error(event)
        if refusal and not (args or "".join(text)):
            raise LlmError("refused", f"{self.conn.label} declined to answer this request.")
        return ChatReply(drop_nulls(args if args else "".join(text)), finish, tokens)

    def stream_error(self, event: dict) -> LlmError:
        err = (event.get("response") or {}).get("error") or event.get("error") or event
        code, message = str(err.get("code") or ""), str(err.get("message") or "")
        status = 429 if any(w in code for w in ("rate_limit", "quota", "usage_limit")) or "usage limit" in message.lower() else \
            404 if "model" in code and "not" in code else 401 if code in ("invalid_api_key", "token_expired", "unauthorized") else 500
        return http_error(self.conn.label, status, json.dumps({"error": {"message": message or code}}), signed_in=True)


async def events(resp):
    """The JSON data of each server-sent event of a streamed response."""
    data: list[str] = []
    async for line in resp.aiter_lines():
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif not line and data:
            payload, data = "\n".join(data), []
            if payload != "[DONE]":
                try:
                    yield json.loads(payload)
                except ValueError:
                    continue
    if data and data != ["[DONE]"]:
        try:
            yield json.loads("\n".join(data))
        except ValueError:
            pass


def new_session_id() -> str:
    return str(uuid.uuid4())
