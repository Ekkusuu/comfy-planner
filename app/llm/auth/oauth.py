"""Pieces every browser sign-in shares: PKCE, a loopback listener that waits for the redirect, pasted redirects, and the credentials record."""
import asyncio
import base64
import hashlib
import json
import secrets
from dataclasses import asdict, dataclass, field
from html import escape
from urllib.parse import parse_qsl, urlsplit

from app.llm.errors import LlmError

LOGIN_TIMEOUT = 300          # seconds the app waits for the browser to come back
REFRESH_MARGIN = 300         # a token that runs out within this many seconds is refreshed first
TOKEN_TIMEOUT = 30           # seconds a token request may take
REVOKE_TIMEOUT = 5


class LoginExpired(Exception):
    """The refresh token was refused (invalid_grant): the user has to sign in again."""


@dataclass
class Credentials:
    """What a subscription login leaves: stored encrypted as JSON."""
    access: str
    refresh: str
    expires_at: float                  # epoch seconds
    client_id: str = ""
    scopes: list = field(default_factory=list)
    email: str = ""
    account_id: str = ""               # ChatGPT account (the older Codex login sends it as a header)
    project_id: str = ""               # Google Cloud project Gemini Code Assist works under
    tier: str = ""

    def expiring(self, now: float, margin: float = REFRESH_MARGIN) -> bool:
        return self.expires_at - now < margin

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Credentials":
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


# ---------- PKCE and random values ----------

def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def pkce() -> tuple[str, str]:
    """(verifier, S256 challenge)."""
    verifier = b64url(secrets.token_bytes(32))
    return verifier, b64url(hashlib.sha256(verifier.encode("ascii")).digest())


def random_value(nbytes: int = 32) -> str:
    return b64url(secrets.token_bytes(nbytes))


def jwt_claims(token: str) -> dict:
    """The claims of a JWT, not verified (see the note in auth/chatgpt.py on why that is enough for an ID token from the token endpoint)."""
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError, UnicodeDecodeError):
        return {}


# ---------- one browser sign-in ----------

@dataclass
class LoginSession:
    provider: str
    state: str
    nonce: str
    verifier: str
    challenge: str
    redirect_uri: str = ""
    port: int = 0
    authorize_url: str = ""
    status: str = "waiting"            # waiting | exchanging | done | error | cancelled | timeout
    message: str = ""
    email: str = ""
    opened_browser: bool = False
    extra: dict = field(default_factory=dict)
    result: asyncio.Future | None = None       # set to the redirect's parameters when the browser comes back (or a redirect is pasted)

    def take(self, params: dict) -> tuple[int, str]:
        """The redirect's parameters, from the loopback listener or a paste: (HTTP status, page text). A wrong `state` is refused and the wait goes on."""
        if self.result is None or self.result.done():
            return 409, "This sign-in is already finished."
        if not secrets.compare_digest(str(params.get("state", "")), self.state):
            return 400, "The sign-in could not be verified (the state did not match). Go back to Comfy Planner and start again."
        if params.get("error"):
            self.result.set_exception(LlmError("login", f"The sign-in was cancelled or refused: {params.get('error_description') or params['error']}"))
            return 200, "The sign-in was cancelled. You can close this tab."
        if not params.get("code"):
            return 400, "The redirect has no sign-in code."
        self.result.set_result(params)
        return 200, "Signed in. You can close this tab and go back to Comfy Planner."

    def submit(self, text: str) -> None:
        """A pasted redirect address, or a bare code. Raises LlmError(config) when it can't be used."""
        text = (text or "").strip()
        if not text:
            raise LlmError("config", "Paste the address the browser went to after signing in, or the code.")
        if "://" in text:
            params = dict(parse_qsl(urlsplit(text).query))
            if "state" not in params and "error" not in params:
                raise LlmError("config", "That address has no state value. Paste the whole address from the browser's address bar.")
        else:
            params = {"code": text, "state": self.state}       # a bare code: nothing to compare, the PKCE verifier still ties it to this sign-in
        status, message = self.take(params)
        if status != 200:
            raise LlmError("config", message)


# ---------- the loopback listener ----------

class PortBusy(Exception):
    pass


class Loopback:
    """A tiny HTTP server on 127.0.0.1 (never any other interface) that answers the browser's redirect to `path` once.
    `ports` are tried in order (0 = any free port)."""

    def __init__(self, ports: tuple[int, ...], path: str, take):
        self.ports, self.path, self.take = ports, path, take
        self.port = 0
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> int:
        for port in self.ports:
            try:
                self._server = await asyncio.start_server(self._handle, "127.0.0.1", port, reuse_address=False)
            except OSError:
                continue
            self.port = self._server.sockets[0].getsockname()[1]
            return self.port
        raise PortBusy(self.ports)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        status, text = 404, "Not found."
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            lines = head.decode("latin-1").split("\r\n")
            method, target, _ = lines[0].split(" ", 2)
            host = next((l.split(":", 1)[1].strip().lower() for l in lines[1:] if l.lower().startswith("host:")), "")
            parts = urlsplit(target)
            # only a request that names this PC can be ours: a web page can't make the browser send another Host name to this port
            if method == "GET" and parts.path == self.path and host.rsplit(":", 1)[0] in ("localhost", "127.0.0.1"):
                status, text = self.take(dict(parse_qsl(parts.query)))
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError, OSError):
            status, text = 400, "Bad request."
        try:
            body = (f"<!doctype html><meta charset=utf-8><title>Comfy Planner</title>"
                    f"<body style='font-family:sans-serif;margin:3em'><p>{escape(text)}</p></body>").encode("utf-8")
            writer.write(f"HTTP/1.1 {status} {'OK' if status == 200 else 'Error'}\r\nContent-Type: text/html; charset=utf-8\r\n"
                         f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n".encode("ascii") + body)
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()


def oauth_error(resp) -> str:
    """The `error` code of an OAuth error answer ('' if there is none)."""
    try:
        data = resp.json()
    except ValueError:
        return ""
    err = data.get("error") if isinstance(data, dict) else ""
    return err if isinstance(err, str) else (err or {}).get("code", "") if isinstance(err, dict) else ""
