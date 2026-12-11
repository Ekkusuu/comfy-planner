"""LoginManager: browser sign-ins, the stored tokens, and refreshing them.

One sign-in per provider can run at a time. `start` opens the provider's own sign-in page in the default browser (only if the address is
on that provider's sign-in host), listens on 127.0.0.1 for the browser's redirect, checks state (and nonce where the flow has one) and
PKCE, and stores the tokens encrypted. The UI polls `status`. A redirect can also be pasted when the browser is on another PC.

Tokens: refreshed when they run out within 5 minutes, one refresh at a time per provider (the others wait for it and use the new token).
A refresh token the provider refuses (invalid_grant) deletes the stored login: "sign in again". Logout asks the provider to revoke the
token (best effort, 5 seconds) and deletes it.
"""
import asyncio
import logging
import time
import webbrowser
from urllib.parse import urlsplit

from app.llm.auth import google
from app.llm.auth.oauth import (LOGIN_TIMEOUT, Credentials, Loopback, LoginExpired, LoginSession, PortBusy, pkce, random_value)
from app.llm.errors import LlmError
from app.llm.secrets import SecretError

log = logging.getLogger("llm")


class LoginManager:
    def __init__(self, store, http, flows: dict, opener=None, clock=time.time, timeout: float = LOGIN_TIMEOUT):
        self.store, self.http, self.flows = store, http, flows
        self.opener = opener or webbrowser.open
        self.clock, self.timeout = clock, timeout
        self.sessions: dict[str, LoginSession] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._listeners: dict[str, Loopback] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._expired: set[str] = set()

    def _flow(self, provider: str):
        try:
            return self.flows[provider]
        except KeyError:
            raise KeyError(f"No sign-in for '{provider}'") from None

    def _lock(self, provider: str) -> asyncio.Lock:
        return self._locks.setdefault(provider, asyncio.Lock())

    @staticmethod
    def name(provider: str) -> str:
        return f"login-{provider}"

    # ---------- what is stored ----------

    def _load(self, provider: str) -> Credentials | None:
        try:
            data = self.store.load(self.name(provider))
        except SecretError:
            return None
        return Credentials.from_dict(data) if data else None

    def account(self, provider: str) -> dict:
        """{"signed_in", "email", "needs_login"}: nothing secret."""
        creds = self._load(provider)
        return {"signed_in": creds is not None, "email": creds.email if creds else "", "needs_login": provider in self._expired and creds is None}

    # ---------- tokens ----------

    async def credentials(self, provider: str) -> Credentials:
        """The stored login with a token that is good for at least 5 more minutes. LlmError('login') when not signed in."""
        creds = self._load(provider)
        if creds is None:
            raise LlmError("login", self._needs_login_text(provider))
        if creds.expiring(self.clock()):
            return await self._refresh(provider, stale=None)
        return creds

    async def force_refresh(self, provider: str, stale: str | None = None) -> Credentials:
        """A new token now (after the provider refused the old one). If another caller already replaced `stale`, its token is used."""
        return await self._refresh(provider, stale=stale or "", force=True)

    async def _refresh(self, provider: str, stale: str | None, force: bool = False) -> Credentials:
        """Shielded: a planning call that is cancelled (its job was removed) must not cut a refresh in half, which would lose
        a refresh token the provider has already replaced."""
        return await asyncio.shield(self._refresh_locked(provider, stale, force))

    async def _refresh_locked(self, provider: str, stale: str | None, force: bool) -> Credentials:
        async with self._lock(provider):      # single flight: whoever comes next finds the fresh token below
            creds = self._load(provider)
            if creds is None:
                raise LlmError("login", self._needs_login_text(provider))
            if force and stale and creds.access != stale:
                return creds
            if not force and not creds.expiring(self.clock()):
                return creds
            try:
                fresh = await self._flow(provider).refresh(self.http, creds)
            except LoginExpired:
                self.store.delete(self.name(provider))
                self._expired.add(provider)
                log.warning("%s login was refused by the provider; it needs signing in again", provider)
                raise LlmError("login", self._needs_login_text(provider, expired=True)) from None
            self.store.save(self.name(provider), fresh.to_dict())
            return fresh

    async def ensure_project(self, provider: str) -> Credentials:
        """Google: the stored login with its Code Assist project (looked up and kept when it is missing)."""
        creds = await self.credentials(provider)
        if creds.project_id:
            return creds
        async with self._lock(provider):
            creds = self._load(provider) or creds
            if not creds.project_id:
                creds.project_id, creds.tier = await google.discover_project(self.http, creds.access, self._flow(provider).sleep)
                self.store.save(self.name(provider), creds.to_dict())
            return creds

    def _needs_login_text(self, provider: str, expired: bool = False) -> str:
        label = self._flow(provider).label
        return f"The {label} login has expired or was revoked. Sign in again in Settings." if expired else f"Not signed in to {label}. Sign in in Settings."

    # ---------- signing in ----------

    async def start(self, provider: str) -> dict:
        """Begin a sign-in: returns the status, with the address to open. LlmError('config') when the fixed port is busy."""
        flow = self._flow(provider)
        await self.cancel(provider)
        verifier, challenge = pkce()
        session = LoginSession(provider, random_value(), random_value(), verifier, challenge)
        session.result = asyncio.get_running_loop().create_future()
        listener = Loopback(flow.ports, flow.path, session.take)
        try:
            session.port = await listener.start()
        except PortBusy as e:
            ports = " or ".join(str(p) for p in e.args[0])
            raise LlmError("config", f"The sign-in needs port {ports} on this PC and something else is using it. "
                                     "Close the program that uses it (a running Codex or Gemini CLI login, for example) and try again.") from None
        session.redirect_uri = f"http://{flow.redirect_host}:{session.port}{flow.path}"
        session.authorize_url = flow.authorize_url(session)
        if urlsplit(session.authorize_url).hostname != flow.auth_host:
            await listener.close()
            raise LlmError("config", "The sign-in address is not on the provider's own sign-in host; it was not opened.")
        try:
            session.opened_browser = bool(await asyncio.to_thread(self.opener, session.authorize_url))
        except Exception:
            session.opened_browser = False
        self.sessions[provider] = session
        self._listeners[provider] = listener
        self._tasks[provider] = asyncio.create_task(self._run(provider, flow, session, listener))
        return self.status(provider)

    async def _run(self, provider: str, flow, session: LoginSession, listener: Loopback):
        try:
            params = await asyncio.wait_for(session.result, self.timeout)
            session.status = "exchanging"
            creds = await flow.exchange(self.http, session, params)
            creds = await flow.finish(self.http, creds)
            self.store.save(self.name(provider), creds.to_dict())
            self._expired.discard(provider)
            session.email, session.status, session.message = creds.email, "done", "Signed in."
        except asyncio.TimeoutError:
            session.status, session.message = "timeout", f"The sign-in wasn't finished within {self.timeout / 60:.0f} minutes."
        except asyncio.CancelledError:
            session.status, session.message = "cancelled", "The sign-in was cancelled."
            raise
        except LoginExpired:
            session.status, session.message = "error", "The sign-in code was refused. Start again."
        except (LlmError, SecretError) as e:
            session.status, session.message = "error", e.message if isinstance(e, LlmError) else str(e)
        except Exception as e:
            log.exception("sign-in to %s failed", provider)
            session.status, session.message = "error", f"The sign-in failed unexpectedly ({type(e).__name__})."
        finally:
            await listener.close()

    async def cancel(self, provider: str) -> dict:
        task = self._tasks.pop(provider, None)
        session = self.sessions.get(provider)
        if task is not None and not task.done():
            if session is not None:
                session.status, session.message = "cancelled", "The sign-in was cancelled."
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        listener = self._listeners.pop(provider, None)
        if listener is not None:
            await listener.close()
        return self.status(provider)

    def paste(self, provider: str, text: str) -> dict:
        """Hand over the address the browser was redirected to (or the bare code), when the browser can't reach this PC's listener."""
        session = self.sessions.get(provider)
        if session is None or session.status != "waiting":
            raise LlmError("config", "No sign-in is waiting. Start one first.")
        session.submit(text)
        return self.status(provider)

    def status(self, provider: str) -> dict:
        flow = self._flow(provider)
        s = self.sessions.get(provider)
        out = {"provider": provider, "label": flow.label, "state": "idle", "message": "", "authorize_url": "", "opened_browser": False,
               "port": 0, **self.account(provider)}
        if s is not None:
            out.update(state=s.status, message=s.message, port=s.port, opened_browser=s.opened_browser,
                       authorize_url=s.authorize_url if s.status == "waiting" else "")
        return out

    async def logout(self, provider: str) -> dict:
        await self.cancel(provider)
        creds = self._load(provider)
        if creds is not None:
            try:
                await asyncio.wait_for(self._flow(provider).revoke(self.http, creds), 6)
            except Exception:
                log.info("%s: the provider could not be asked to revoke the token; it is deleted here anyway", provider)
        self.store.delete(self.name(provider))
        self._expired.discard(provider)
        self.sessions.pop(provider, None)
        return self.status(provider)

    async def close(self):
        for provider in list(self._tasks):
            await self.cancel(provider)
