"""Small async client for ComfyUI's HTTP + websocket API."""
import asyncio
import json
import logging
import struct
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import websockets

from app.comfy.liveness import Liveness

log = logging.getLogger("comfy")

# Binary websocket frames from ComfyUI (protocol.py, BinaryEventTypes): a 4-byte big-endian event type, then the payload.
PREVIEW_IMAGE = 1                # payload: 4-byte image format (1 JPEG, 2 PNG), then the image bytes
PREVIEW_IMAGE_WITH_METADATA = 4  # payload: 4-byte JSON length, the JSON (with prompt_id), then the image bytes
# The preview method asked for with each prompt (extra_data.preview_method). "taesd" decodes each step with the model's
# small preview decoder from models/vae_approx (lighttaew2_1 for Anima, Krea-2 and Qwen Image), which gives a real
# picture; a model without its decoder file falls back to ComfyUI's cheap latent-to-RGB colours. Previews never change
# the saved image. The server's own --preview-method default is "none".
PREVIEW_METHOD = "taesd"
# The reachability check (/system_stats) keeps its answer this long, and gives up connecting after a short time: on Windows a
# refused connection to a closed port takes about 2 seconds to report, and the UI, the queue and the setup page all ask often.
STATS_CACHE_SECONDS = 3.0
LOCAL_CONNECT_SECONDS = 0.5      # connecting to this machine is instant when ComfyUI is running
REMOTE_CONNECT_SECONDS = 3.0     # also used on this machine to make sure, once a quick check of a running ComfyUI has failed
PROBE_WAIT_SECONDS = 4.0         # a caller of the check waits this long, then takes "busy"; the check itself carries on

# ComfyUI answers HTTP late, or not for a while, when it samples or loads a model. A late answer is not a missing ComfyUI.
CONNECT_SECONDS = 5.0
READ_SECONDS = 30.0
READ_AGAIN_SECONDS = 60.0        # requests that are safe to repeat get one more, longer try
STATS_READ_SECONDS, STATS_AGAIN_SECONDS = 10.0, 30.0
OBJECT_INFO_SECONDS, OBJECT_INFO_AGAIN_SECONDS = 120.0, 180.0
PROMPT_READ_SECONDS = 60.0       # waiting for /prompt's answer is better than having to find out whether it arrived
STOP_READ_SECONDS, STOP_AGAIN_SECONDS = 5.0, 10.0    # /interrupt and /queue delete: a cancel is waiting for them
SUBMIT_LOOKS = 2                 # an unanswered /prompt is looked for this often before it is sent again
BUSY_BACKOFF = (2.0, 5.0, 10.0)  # waits between tries while ComfyUI is busy; the last one repeats

WS_OPEN_SECONDS = 20.0
WS_PING_SECONDS = 60.0           # a busy ComfyUI answers pings late
FOLLOW_CHECK_SECONDS = 30.0      # /history is looked at this often too, in case the websocket missed the end
RESUMED_CHECK_SECONDS = 5.0      # ... and more often after a dropped websocket
RESUME_POLL_SECONDS = 2.0
LOST_CHECKS = 2                  # this many checks without the prompt in queue or history: ComfyUI has forgotten it


def backoff():
    yield from BUSY_BACKOFF
    while True:
        yield BUSY_BACKOFF[-1]


class ComfyError(Exception):
    """ComfyUI answered with an error (bad graph, failed execution, ...)."""


class ComfyUnreachable(ComfyError):
    """ComfyUI isn't running or can't be reached."""


class ComfyBusy(ComfyError):
    """ComfyUI took the connection but didn't answer in time: it is there, and working on something."""


class ComfyLost(ComfyError):
    """ComfyUI answers but no longer has the prompt (it was restarted, or its queue was cleared)."""


class ComfyInterrupted(ComfyError):
    """The running prompt was interrupted (cancel)."""


@dataclass
class OutputImage:
    filename: str
    subfolder: str = ""
    type: str = "output"


class ComfyClient:
    def __init__(self, base_url: str, client_id: str | None = None):
        self.client_id = client_id or uuid.uuid4().hex
        self._probe: asyncio.Task | None = None   # the /system_stats check under way, shared by its callers
        self._active: str | None = None           # the prompt run() is waiting for
        self._answered: set[str] = set()          # prompt ids we have been given
        self._connect(base_url)

    def _connect(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self._local = (urlsplit(self.base_url).hostname or "") in ("127.0.0.1", "localhost", "::1")
        self._http = httpx.AsyncClient(base_url=self.base_url, timeout=httpx.Timeout(READ_SECONDS, connect=CONNECT_SECONDS))
        self._object_info: dict | None = None
        self.live = Liveness()
        self._stats: float | None = None          # when the last check came to a conclusion
        self._last_stats: dict = {}               # the last /system_stats answer
        if self._probe:
            self._probe.cancel()
        self._probe = None

    async def set_url(self, base_url: str):
        """Point at another ComfyUI address (a changed setting); what was cached from the old one is dropped."""
        old = self._http
        self._connect(base_url)
        await old.aclose()

    async def close(self):
        if self._probe:
            self._probe.cancel()
        await self._http.aclose()

    async def _request(self, method: str, path: str, read: float = READ_SECONDS, again: float | None = None,
                       connect: float = CONNECT_SECONDS, **kw) -> httpx.Response:
        """One request. `again`, only for requests that are safe to repeat: try once more with this read timeout."""
        try:
            resp = await self._http.request(method, path, timeout=httpx.Timeout(read, connect=connect), **kw)
        except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as e:
            self.live.slow()
            if again:
                return await self._request(method, path, read=again, connect=connect, **kw)
            raise ComfyBusy(f"ComfyUI at {self.base_url} is busy and didn't answer in time.") from e
        except (httpx.NetworkError, httpx.ConnectTimeout, httpx.RemoteProtocolError) as e:
            refused, no_connection = isinstance(e, httpx.ConnectError), isinstance(e, httpx.ConnectTimeout)
            if again and not (refused or no_connection):   # a connection that broke, such as an old kept-alive one
                return await self._request(method, path, read=again, connect=connect, **kw)
            self.live.failed(nothing_listens=refused or (no_connection and self._local), refused=refused)
            raise ComfyUnreachable(self._not_reachable()) from e
        self.live.ok()
        return resp

    def _not_reachable(self) -> str:
        return f"ComfyUI isn't reachable at {self.base_url}"

    async def _json(self, method: str, path: str, **kw):
        resp = await self._request(method, path, **kw)
        if resp.status_code >= 400:
            raise ComfyError(f"ComfyUI {path} returned {resp.status_code}: {resp.text[:1000]}")
        return resp.json() if resp.content else {}

    async def _patiently(self, call):
        """Repeat a safe call while ComfyUI is busy or briefly out of reach; give up once it counts as offline."""
        for delay in backoff():
            try:
                return await call()
            except ComfyBusy:
                pass
            except ComfyUnreachable:
                if self.live.offline:
                    raise
            await asyncio.sleep(delay)

    # ---------- info ----------

    @property
    def busy(self) -> bool:
        return self.live.busy

    @property
    def offline(self) -> bool:
        return self.live.offline

    @property
    def active_prompt(self) -> str | None:
        """The id of our prompt that ComfyUI has, or may have by now: set as soon as it is sent."""
        return self._active

    async def system_stats(self, fresh: bool = False) -> dict:
        """ComfyUI's /system_stats. While ComfyUI is only slow, or has just stopped answering, the last answer ({} if there is
        none); ComfyUnreachable once the checks agree that it is gone (app/comfy/liveness.py). A check's result is kept for
        STATS_CACHE_SECONDS unless `fresh`."""
        if not fresh and self._stats is not None and time.monotonic() - self._stats < STATS_CACHE_SECONDS:
            return self._stats_answer()
        probe = self._probe
        if probe is None or probe.done():
            probe = self._probe = asyncio.ensure_future(self._check_stats())
            probe.add_done_callback(lambda t: t.cancelled() or t.exception())   # may finish after every caller has left
        done, _ = await asyncio.wait({probe}, timeout=PROBE_WAIT_SECONDS)
        if not done:
            self.live.waiting()
        if not done or probe.cancelled():   # cancelled: the address changed meanwhile
            return self._stats_answer()
        return probe.result()

    async def _check_stats(self) -> dict:
        connect = LOCAL_CONNECT_SECONDS if self._local and not self.live.failing else REMOTE_CONNECT_SECONDS
        try:
            self._last_stats = await self._json("GET", "/system_stats", read=STATS_READ_SECONDS, again=STATS_AGAIN_SECONDS, connect=connect)
        except ComfyBusy:
            pass
        except ComfyUnreachable:
            if not self.live.offline:
                return self._last_stats   # not settled: the next caller checks again
        self._stats = time.monotonic()
        return self._stats_answer()

    def _stats_answer(self) -> dict:
        if self.live.offline:
            raise ComfyUnreachable(self._not_reachable())
        return self._last_stats

    async def is_up(self, fresh: bool = False) -> bool:
        try:
            await self.system_stats(fresh)
            return True
        except ComfyError:
            return False

    async def object_info(self, refresh: bool = False) -> dict:
        """All node definitions; cached for the session."""
        if self._object_info is None or refresh:
            self._object_info = await self._json("GET", "/object_info", read=OBJECT_INFO_SECONDS, again=OBJECT_INFO_AGAIN_SECONDS)
        return self._object_info

    # ---------- running ----------

    async def queue_prompt(self, graph: dict, preview_method: str | None = None) -> str:
        """POST /prompt; returns the prompt_id. Raises ComfyError with ComfyUI's node errors.
        preview_method asks ComfyUI for step previews for this prompt only (its server default stays untouched).

        When the answer doesn't come, ComfyUI may have the prompt anyway, so it is looked for in the queue and history and
        only sent again after SUBMIT_LOOKS looks without it. We choose the prompt_id, so it can be found by it (a ComfyUI
        that picks its own ids is matched by our client_id and the graph)."""
        ref = str(uuid.uuid4())
        body = {"prompt": graph, "client_id": self.client_id, "prompt_id": ref}
        if preview_method:
            body["extra_data"] = {"preview_method": preview_method}
        unanswered, looks = False, 0
        for delay in backoff():
            try:
                if unanswered:
                    found = await self._find_prompt(ref, graph)
                    if found:
                        self._answered.add(found)
                        return found
                    looks += 1
                if not unanswered or looks >= SUBMIT_LOOKS:
                    unanswered, looks = False, 0
                    self._active = ref      # a cancel while the answer is outstanding names this one
                    resp = await self._request("POST", "/prompt", read=PROMPT_READ_SECONDS, json=body)
                    if resp.status_code >= 400:
                        raise ComfyError(_explain_prompt_error(resp))
                    prompt_id = resp.json()["prompt_id"]
                    self._answered.add(prompt_id)
                    return prompt_id
            except ComfyBusy:
                unanswered, looks = True, 0
                log.info("ComfyUI is busy; looking for the prompt before sending it again")
            except ComfyUnreachable as e:
                if self.live.offline:
                    raise
                if not isinstance(e.__cause__, (httpx.ConnectError, httpx.ConnectTimeout)):
                    unanswered = True   # the connection broke: the request may have arrived
            await asyncio.sleep(delay)

    async def _find_prompt(self, ref: str, graph: dict) -> str | None:
        """The id under which ComfyUI has the prompt we sent, in its queue or its latest history."""
        queue = await self._json("GET", "/queue", again=READ_AGAIN_SECONDS)
        found = self._match(queue.get("queue_running", []) + queue.get("queue_pending", []), ref, graph)
        if found:
            return found
        recent = await self._json("GET", "/history", params={"max_items": 20}, again=READ_AGAIN_SECONDS)
        return self._match([entry.get("prompt") for entry in recent.values()], ref, graph)

    def _match(self, items: list, ref: str, graph: dict) -> str | None:
        """Queue items are [number, prompt_id, graph, extra_data, ...]."""
        for item in items:
            if not item or len(item) < 4:
                continue
            if item[1] == ref:
                return ref
            if item[1] not in self._answered and item[3].get("client_id") == self.client_id and _nodes(item[2]) == _nodes(graph):
                return item[1]
        return None

    async def history(self, prompt_id: str) -> dict | None:
        data = await self._json("GET", f"/history/{prompt_id}", again=READ_AGAIN_SECONDS)
        return data.get(prompt_id)

    async def view(self, image: OutputImage) -> bytes:
        params = {"filename": image.filename, "subfolder": image.subfolder, "type": image.type}
        resp = await self._patiently(lambda: self._request("GET", "/view", params=params))
        if resp.status_code >= 400:
            raise ComfyError(f"/view failed for {image.filename}: {resp.status_code}")
        return resp.content

    async def upload_image(self, name: str, data: bytes) -> str:
        """Upload into ComfyUI's input folder; returns the stored file name."""
        resp = await self._json("POST", "/upload/image", files={"image": (name, data, "application/octet-stream")},
                                data={"overwrite": "true"})
        return resp["name"]

    async def interrupt(self, prompt_id: str | None = None):
        """Stop what is running. With a prompt given, or one of ours under way, only that one is named, so that a repeated or late
        request can't stop another (a ComfyUI that can't aim stops whatever is running)."""
        prompt_id = prompt_id or self._active
        await self._stop("/interrupt", {"prompt_id": prompt_id} if prompt_id else None)

    async def delete_queued(self, prompt_ids: list[str] | None = None):
        """Remove pending prompts from ComfyUI's queue (all of them if no ids are given)."""
        await self._stop("/queue", {"delete": prompt_ids} if prompt_ids else {"clear": True})

    async def _stop(self, path: str, body: dict | None):
        """A request of a cancel: safe to repeat, and one that was sent but not answered is acted on when ComfyUI gets to it."""
        try:
            await self._json("POST", path, read=STOP_READ_SECONDS, again=STOP_AGAIN_SECONDS, json=body)
        except ComfyBusy:
            log.warning("ComfyUI is busy and hasn't confirmed %s yet", path)

    async def queue_state(self) -> tuple[list[tuple[str, str | None]], list[tuple[str, str | None]]]:
        """ComfyUI's own queue as (running, pending), whoever filled it: (prompt_id, client_id of the sender) for each job."""
        data = await self._json("GET", "/queue", again=READ_AGAIN_SECONDS)

        def jobs(key):      # an item is [number, prompt_id, graph, extra_data, ...]
            return [(item[1], (item[3] if len(item) > 3 else {}).get("client_id")) for item in data.get(key, [])]
        return jobs("queue_running"), jobs("queue_pending")

    async def free(self, unload_models: bool = True):
        await self._json("POST", "/free", json={"unload_models": unload_models, "free_memory": True})

    # ---------- run one graph and wait ----------

    async def run(self, graph: dict, on_event: Callable[[dict], None] | None = None,
                  on_preview: Callable[[bytes], None] | None = None) -> list[OutputImage]:
        """Queue a graph, follow progress on the websocket, return the saved output images.

        on_event gets {"type": "queued"|"progress"|"executing", ...} dicts. With on_preview, ComfyUI is asked for step
        previews and on_preview gets the JPEG/PNG bytes of each one (nothing if ComfyUI sends none).

        ComfyBusy comes only before anything was sent, so the call can simply be repeated. A busy ComfyUI is waited for
        from then on. ComfyUnreachable: it counts as offline. ComfyLost: it no longer has the prompt.
        """
        emit = on_event or (lambda e: None)
        ws_url = self.base_url.replace("http", "ws", 1) + f"/ws?clientId={self.client_id}"
        try:
            ws = await self._open_socket(ws_url)
        except (OSError, websockets.WebSocketException) as e:
            if not await self.is_up(fresh=True):
                raise ComfyUnreachable(self._not_reachable()) from e
            if isinstance(e, OSError) or self.live.busy or self.live.failing:
                raise ComfyBusy(f"ComfyUI at {self.base_url} is busy and didn't open the progress websocket.") from e
            raise ComfyError(f"Could not open the progress websocket: {e}") from e
        try:
            prompt_id = await self.queue_prompt(graph, PREVIEW_METHOD if on_preview else None)
            self._active = prompt_id
            emit({"type": "queued", "prompt_id": prompt_id})
            try:
                with self.live.following():
                    await self._follow(ws, prompt_id, emit, on_preview, lambda: self._finished(prompt_id), FOLLOW_CHECK_SECONDS)
            except (OSError, websockets.WebSocketException):
                log.info("the progress websocket dropped; waiting for the result")
                await self._resume(ws_url, prompt_id, emit, on_preview)
            return await self._patiently(lambda: self.outputs(prompt_id))
        finally:
            self._active = None
            await ws.close()

    async def _open_socket(self, url: str):
        return await websockets.connect(url, max_size=None, open_timeout=WS_OPEN_SECONDS, ping_timeout=WS_PING_SECONDS)

    async def _follow(self, ws, prompt_id: str, emit: Callable[[dict], None], on_preview: Callable[[bytes], None] | None = None,
                      check=None, every: float = 0):
        """Read websocket messages until our prompt finishes, or `check` (awaited every `every` seconds) says it has."""
        check_at = time.monotonic() + every
        while True:
            if check:
                if time.monotonic() >= check_at:
                    if await check():
                        return
                    check_at = time.monotonic() + every
                try:
                    raw = await asyncio.wait_for(ws.recv(), max(0.01, check_at - time.monotonic()))
                except asyncio.TimeoutError:
                    continue
            else:
                raw = await ws.recv()
            self.live.heard()
            if isinstance(raw, bytes):   # binary preview frame
                image = parse_preview_frame(raw, prompt_id) if on_preview else None
                if image:
                    try:
                        on_preview(image)
                    except Exception:
                        log.warning("preview frame ignored", exc_info=True)
                continue
            msg = json.loads(raw)
            kind, data = msg.get("type"), msg.get("data", {})
            if data.get("prompt_id") not in (None, prompt_id):
                continue
            if kind == "progress":
                emit({"type": "progress", "value": data["value"], "max": data["max"], "node": data.get("node")})
            elif kind == "executing":
                if data.get("node") is None:
                    return
                emit({"type": "executing", "node": data["node"]})
            elif kind == "execution_success":
                return
            elif kind == "execution_interrupted":
                raise ComfyInterrupted("Interrupted")
            elif kind == "execution_error":
                raise ComfyError(f'{data.get("node_type")}: {data.get("exception_message", "execution error")}'.strip())

    async def _finished(self, prompt_id: str) -> bool:
        """Whether /history has the result already (False when ComfyUI can't say just now)."""
        try:
            data = await self._json("GET", f"/history/{prompt_id}", read=STATS_READ_SECONDS)
        except (ComfyBusy, ComfyUnreachable):
            return False
        return _completed(data.get(prompt_id))

    async def _resume(self, ws_url: str, prompt_id: str, emit: Callable[[dict], None], on_preview: Callable[[bytes], None] | None):
        """The websocket dropped mid-run: wait for the result in /history, reconnecting for progress, for as long as
        ComfyUI counts as there and has the prompt."""
        missing = 0

        async def over() -> bool:
            nonlocal missing
            try:
                queue = await self._json("GET", "/queue", again=READ_AGAIN_SECONDS)   # asked first: a prompt moves from
                entry = await self.history(prompt_id)                                 # the queue to the history in one step
            except (ComfyBusy, ComfyUnreachable):
                if self.live.offline:
                    raise ComfyUnreachable(self._not_reachable()) from None
                missing = 0
                return False
            if _completed(entry):
                return True
            queued = [item[1] for item in queue.get("queue_running", []) + queue.get("queue_pending", [])]
            missing = missing + 1 if entry is None and prompt_id not in queued else 0
            if missing >= LOST_CHECKS:
                raise ComfyLost("ComfyUI no longer has this image's prompt.")
            return False

        while not await over():
            try:
                ws = await self._open_socket(ws_url)
                try:
                    with self.live.following():
                        await self._follow(ws, prompt_id, emit, on_preview, over, RESUMED_CHECK_SECONDS)
                    return
                finally:
                    await ws.close()
            except (OSError, websockets.WebSocketException):
                await asyncio.sleep(RESUME_POLL_SECONDS)

    async def outputs(self, prompt_id: str) -> list[OutputImage]:
        """Saved (type=output) images of a finished prompt, in node order."""
        entry = await self.history(prompt_id)
        if not entry:
            raise ComfyError(f"No history entry for prompt {prompt_id}")
        status = entry.get("status", {})
        if status.get("status_str") == "error":
            if any(m[0] == "execution_interrupted" for m in status.get("messages", [])):
                raise ComfyInterrupted("Interrupted")
            msgs = [m[1] for m in status.get("messages", []) if m[0] == "execution_error"]
            raise ComfyError(msgs[0].get("exception_message", "execution error") if msgs else "execution error")
        images = [OutputImage(i["filename"], i.get("subfolder", ""), i.get("type", "output"))
                  for out in entry.get("outputs", {}).values() for i in out.get("images", [])]
        return [i for i in images if i.type == "output"]


def _completed(entry: dict | None) -> bool:
    return bool(entry) and entry.get("status", {}).get("completed") is not None


def _nodes(graph: dict) -> dict:
    """What a graph asks for, without anything ComfyUI may add to its nodes."""
    return {key: (node.get("class_type"), node.get("inputs")) for key, node in graph.items() if isinstance(node, dict)}


def parse_preview_frame(raw: bytes, prompt_id: str | None = None) -> bytes | None:
    """The JPEG or PNG bytes inside a binary preview frame, or None for anything else (other event types, short or
    damaged frames, a frame that belongs to another prompt). Never raises: a bad frame must not touch the job."""
    try:
        if len(raw) < 8:
            return None
        kind = struct.unpack(">I", raw[:4])[0]
        if kind == PREVIEW_IMAGE:
            image = raw[8:]                       # 4 bytes of image format, then the image
        elif kind == PREVIEW_IMAGE_WITH_METADATA:
            size = struct.unpack(">I", raw[4:8])[0]
            meta = json.loads(raw[8:8 + size])
            if prompt_id and meta.get("prompt_id") not in (None, prompt_id):
                return None
            image = raw[8 + size:]
        else:
            return None
        return image if image.startswith((b"\xff\xd8", b"\x89PNG")) else None
    except (ValueError, struct.error, AttributeError):
        return None


def _explain_prompt_error(resp: httpx.Response) -> str:
    """Readable message from a rejected /prompt (node_errors lists what's wrong)."""
    try:
        body = resp.json()
    except ValueError:
        return f"ComfyUI rejected the prompt ({resp.status_code}): {resp.text[:500]}"
    err = body.get("error", {})
    parts = [err.get("message", "prompt rejected")]
    for nid, node in (body.get("node_errors") or {}).items():
        for e in node.get("errors", []):
            parts.append(f'node {nid} ({node.get("class_type")}): {e.get("message")} {e.get("details", "")}'.strip())
    return "; ".join(parts)
