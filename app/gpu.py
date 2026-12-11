"""GpuLease: one phase at a time owns the GPU. Planning and card building hold it while the LLM is loaded."""
import asyncio
import logging
import shutil
from contextlib import asynccontextmanager

import httpx

from app.comfy.client import ComfyError, ComfyUnreachable
from app.llm.server import LlmServerError

log = logging.getLogger("gpu")
COMFY_POLL_SECONDS = 2.0         # how often ComfyUI's queue is asked while the lease waits for it, and while the LLM holds the GPU
OUTSIDE_JOB_WAIT = "Waiting for ComfyUI to finish a job started outside the app"


class GpuWaitStopped(Exception):
    """The holder gave up while the lease was still waiting for the GPU."""


class GpuLease:
    """`async with lease:` waits for the queue to finish its current image and for ComfyUI's own queue to be empty, unloads ComfyUI's
    models, starts the LLM server, and on exit stops the server (confirming the process is gone) and lets the queue continue.

    With `[llm] keep_loaded_seconds` above 0 the server is instead left loaded after a clean exit, so a plan that follows soon
    skips the model load. The queue is released then, but it never generates while the LLM holds the GPU: before each image the
    worker calls `free_for_images`, which stops a kept server first. A kept server is also stopped when nothing takes it
    again within that many seconds. All stops of a kept server happen under the lock, so a new session never meets a half-stopped one.

    With a provider other than Local in use (an API key or a sign-in) the model runs elsewhere: the session only takes the lock,
    so plans and card builds still go one at a time, but it neither pauses the queue, nor unloads ComfyUI, nor starts llama-server."""

    def __init__(self, worker, comfy, server, config=None):
        self.worker, self.comfy, self.server, self.config = worker, comfy, server, config
        self._lock = asyncio.Lock()      # only one holder at a time
        self._kept_until: float | None = None    # loop time when a kept-loaded server is stopped; None = none is kept
        self._watcher: asyncio.Task | None = None
        self._outside_watch: asyncio.Task | None = None    # logs a job started outside the app while the LLM holds the GPU
        self._stop_on_leave = False      # set by a holder whose LLM server failed: that server must not be kept
        self._remote = False             # the holder uses a remote provider: it took neither the queue nor the GPU

    @property
    def active(self) -> bool:
        return self._lock.locked()

    @property
    def keep_seconds(self) -> float:
        return float(self.config.llm_keep_loaded_seconds) if self.config else 0.0

    @property
    def remote(self) -> bool:
        """True when the model in use is not the local llama-server."""
        active = getattr(self.config, "active", None)      # a stand-in config without connections means local
        return active is not None and not active.is_local

    @property
    def kept(self) -> bool:
        """True while the LLM server is left loaded between sessions."""
        return self._kept_until is not None

    def stop_on_leave(self):
        """For the holder: the LLM server failed, so don't keep it loaded when the lease is given back."""
        self._stop_on_leave = True

    async def __aenter__(self):
        return await self.enter()

    async def enter(self, progress=None, stopped=None):
        """Take the GPU. `progress(stage)` is called with "waiting" (for the queue to reach an image boundary and ComfyUI to be idle)
        and "loading" (unloading ComfyUI's models and starting the LLM). While the wait is for a job started outside the app it is
        called as `progress("waiting", reason)`. When `stopped()` turns true during the wait, GpuWaitStopped is raised and
        nothing is loaded."""
        say = progress or (lambda stage, reason=None: None)
        await self._lock.acquire()
        self._remote = self.remote
        if self._remote:
            try:
                if self._kept_until is not None:        # a local server kept loaded from before the switch: give its VRAM back
                    self._kept_until = None
                    await self._stop_kept("the language model changed")
            except BaseException:
                self._remote = False
                self._lock.release()
                raise
            return self
        self._kept_until, self._stop_on_leave = None, False     # taken back: the idle stop finds nothing to do
        try:
            say("waiting")
            await self._wait_for_gpu(say, stopped or (lambda: False))
            say("loading")
            await self._free_comfy()
            await self.server.start()
            self._outside_watch = asyncio.create_task(self._watch_outside())
        except BaseException:
            await self._leave()
            raise
        return self

    async def __aexit__(self, exc_type, *exc):
        await self._leave(keep=exc_type is None)

    @asynccontextmanager
    async def session(self, progress=None, stopped=None):
        """`async with lease.session(progress):` like `async with lease:`, with stage reports and a way out of the wait (see enter)."""
        await self.enter(progress, stopped)
        clean = False
        try:
            yield self
            clean = True
        finally:
            await self._leave(keep=clean)

    async def _wait_for_gpu(self, say, stopped):
        """Pause the queue, then wait until its current image is done and ComfyUI's own queue is empty: a job sent from ComfyUI's
        window or by another tool uses the GPU just the same."""
        holding = asyncio.ensure_future(self.worker.hold())
        asking = reason = None
        try:
            await asyncio.sleep(0)      # lets hold() pause the queue, and finish at once when no image is running
            while True:
                asking = asyncio.ensure_future(self._comfy_jobs())
                while not asking.done() and not stopped():      # a slow answer must not delay a cancel
                    await asyncio.wait({asking}, timeout=COMFY_POLL_SECONDS)
                if stopped():
                    raise GpuWaitStopped("Cancelled while waiting for the graphics card")
                jobs = asking.result()
                if holding.done():
                    holding.result()
                    if jobs == []:
                        return
                if jobs is not None:        # no answer: the reason last given still stands
                    outside = any(sender != self.comfy.client_id for _, sender in jobs)
                    now = OUTSIDE_JOB_WAIT if outside else None
                    if now != reason:
                        reason = now
                        if outside:
                            log.info("waiting for a ComfyUI job started outside the app")
                            say("waiting", now)
                        else:
                            say("waiting")
                    if outside and getattr(self.server, "running", False):      # kept loaded from before: that job needs the VRAM
                        await self._stop_kept("ComfyUI is busy")
                if holding.done():
                    await asyncio.sleep(COMFY_POLL_SECONDS)
                else:
                    await asyncio.wait({holding}, timeout=COMFY_POLL_SECONDS)
        finally:
            holding.cancel()        # no effect once done; the caller releases the queue
            if asking is not None:
                asking.cancel()

    async def _comfy_jobs(self) -> list | None:
        """The jobs running or pending in ComfyUI. [] when it is idle or off (nothing to share the GPU with), None when it is
        there but can't say just now. The client's own timeouts decide how long an answer may take."""
        try:
            running, pending = await self.comfy.queue_state()
        except ComfyUnreachable as e:
            # off only when no connection was made (a late or broken answer comes this way too) and the client's checks agree that
            # ComfyUI is gone: one failed connection to a running one doesn't say so (app/comfy/liveness.py)
            no_connection = e.__cause__ is None or isinstance(e.__cause__, (httpx.ConnectError, httpx.ConnectTimeout))
            return [] if no_connection and getattr(self.comfy, "offline", True) else None
        except (ComfyError, httpx.HTTPError, ValueError):
            return None
        return running + pending

    async def _watch_outside(self):
        """The queue sends nothing while the lease is held, so a job in ComfyUI then is someone else's. It can't be stopped from
        here; the log says why planning may be slow."""
        while True:
            await asyncio.sleep(COMFY_POLL_SECONDS)
            if await self._comfy_jobs():
                log.warning("ComfyUI started a job outside the app while the LLM holds the GPU; planning may be slow")
                return

    async def _free_comfy(self):
        try:
            await self.comfy.free()
        except ComfyError:
            log.info("ComfyUI is not reachable; nothing to unload")   # nothing of ours is on the GPU then

    async def _leave(self, keep: bool = False):
        """Give the GPU back: stop the server (or, after a clean session with keep_loaded_seconds set and no image waiting, leave it
        loaded and start the idle timer), then release the queue and the lock."""
        if self._remote:        # nothing of ours is on the GPU and the queue was never held
            self._remote = False
            self._lock.release()
            return
        if self._outside_watch is not None:
            self._outside_watch.cancel()
            self._outside_watch = None
        keep = (keep and not self._stop_on_leave and self.keep_seconds > 0 and self.server.running
                and not self.worker.has_work())
        stopped = False
        try:
            if keep:
                self._kept_until = asyncio.get_running_loop().time() + self.keep_seconds
                if self._watcher is None or self._watcher.done():
                    self._watcher = asyncio.create_task(self._watch_idle())
                log.info("LLM kept loaded for %.0f s", self.keep_seconds)
            else:
                await self.server.stop()
                stopped = True
        finally:
            self.worker.release()    # a stuck LLM process raises above, but the queue still continues
            self._lock.release()
        if stopped:
            log.info("LLM stopped; free VRAM: %s", await free_vram())

    # ---------- a server kept loaded ----------

    async def free_for_images(self):
        """Called by the queue worker before each image: stop a kept LLM server so the image gets the whole GPU. If a session
        holds the lock this waits for it, and the session's own exit decides again."""
        if self._kept_until is None:
            return
        async with self._lock:
            if self._kept_until is not None:
                self._kept_until = None
                await self._stop_kept("an image is waiting")

    async def _watch_idle(self):
        """Stop the kept server once nobody has taken it for keep_seconds. The deadline is re-read after every wait and again under
        the lock, so a session that took the server and gave it back meanwhile just pushes the stop later."""
        loop = asyncio.get_running_loop()
        while True:
            until = self._kept_until
            if until is None:
                return
            if until > loop.time():
                await asyncio.sleep(until - loop.time())
                continue
            async with self._lock:
                if self._kept_until is None or self._kept_until > loop.time():
                    continue
                self._kept_until = None
                await self._stop_kept("idle")
            return

    async def _stop_kept(self, why: str):
        try:
            await self.server.stop()
        except LlmServerError as e:
            log.warning("kept LLM server did not stop: %s", e)     # the next start refuses while it still answers, and says why
        log.info("LLM stopped (%s); free VRAM: %s", why, await free_vram())

    async def close(self):
        """App shutdown: end the idle timer (the caller stops the server itself)."""
        self._kept_until = None
        if self._watcher is not None:
            self._watcher.cancel()
            await asyncio.gather(self._watcher, return_exceptions=True)


async def free_vram() -> str:
    """Free GPU memory from nvidia-smi, for the log (so a leaked LLM process shows up). '?' if unavailable."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return "?"
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(exe, "--query-gpu=memory.free", "--format=csv,noheader",
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 10)
        return out.decode().strip() or "?"
    except (OSError, asyncio.TimeoutError):
        return "?"
    finally:
        if proc is not None and proc.returncode is None:   # timed out or cancelled: don't leave it running
            proc.kill()
