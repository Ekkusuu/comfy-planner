"""Stand-ins for the LLM provider tests: nothing here talks to a real provider, and nothing is a real key or token."""
import base64
import json

import httpx

from app.llm.secrets import SecretStore


class FakeProtector:
    """Stands in for Windows DPAPI: reversible, and the stored bytes are not the plain text."""

    def protect(self, data: bytes) -> bytes:
        return b"FAKE1:" + base64.b64encode(data)[::-1]

    def unprotect(self, data: bytes) -> bytes:
        return base64.b64decode(data.removeprefix(b"FAKE1:")[::-1])


def fake_store(tmp_path) -> SecretStore:
    return SecretStore(tmp_path / "credentials", FakeProtector())


class Router:
    """An httpx transport that answers by (method, URL prefix). `calls` records every request that arrived."""

    def __init__(self):
        self.routes: list[tuple[str, str, object]] = []
        self.calls: list[httpx.Request] = []

    def add(self, method: str, prefix: str, answer):
        """`answer` is an httpx.Response, a dict (200 JSON), or a function(request) -> Response | dict."""
        self.routes.append((method, prefix, answer))
        return self

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        for method, prefix, answer in self.routes:
            if request.method == method and str(request.url).startswith(prefix):
                out = answer(request) if callable(answer) else answer
                return httpx.Response(200, json=out) if isinstance(out, (dict, list)) else out
        return httpx.Response(599, text=f"no fake route for {request.method} {request.url}")

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    def sent(self, prefix: str) -> list[httpx.Request]:
        return [r for r in self.calls if str(r.url).startswith(prefix)]


def body(request: httpx.Request) -> dict:
    return json.loads(request.content) if request.content else {}


def form(request: httpx.Request) -> dict:
    from urllib.parse import parse_qsl
    return dict(parse_qsl(request.content.decode()))


def sse(*events: dict) -> httpx.Response:
    """A streamed Responses answer."""
    text = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})


def chat_answer(text: str, finish: str = "stop") -> dict:
    return {"choices": [{"message": {"content": text}, "finish_reason": finish}]}


def jwt(claims: dict) -> str:
    """An unsigned JWT-shaped string for the ID-token checks."""
    def part(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{part({'alg': 'none'})}.{part(claims)}.sig"
