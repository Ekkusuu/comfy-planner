"""ComfyUI busy is not offline: timeouts mean busy, offline needs repeated failed connections."""
import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.comfy.client import ComfyBusy, ComfyClient, ComfyInterrupted, ComfyLost, ComfyUnreachable
from app.comfy.liveness import OFFLINE_FAILURES, Liveness
from app.main import create_app
from tests.conftest import TAGWF, import_fixture
from tests.test_queue import make_job


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def client_with(handler, client_id="mine"):
    comfy = ComfyClient("http://127.0.0.1:8188", client_id=client_id)
    comfy._http = httpx.AsyncClient(base_url=comfy.base_url, transport=httpx.MockTransport(handler))
    return comfy


@pytest.fixture
def fast_backoff(monkeypatch):
    import app.comfy.client as cc
    monkeypatch.setattr(cc, "BUSY_BACKOFF", (0, 0, 0, 0, 0, 0, 0, 0))
    monkeypatch.setattr(cc, "RESUME_POLL_SECONDS", 0)
    monkeypatch.setattr(cc, "FOLLOW_CHECK_SECONDS", 30.0)
    monkeypatch.setattr(cc, "RESUMED_CHECK_SECONDS", 5.0)


@pytest.fixture
async def tagwf(library):
    return await import_fixture(library, TAGWF)


# ---------- timeouts are busy, not offline ----------

async def test_read_timeout_is_busy_not_offline():
    def handler(request):
        raise httpx.ReadTimeout("slow")
    comfy = client_with(handler)
    try:
        with pytest.raises(ComfyBusy):
            await comfy._request("GET", "/system_stats")
        assert comfy.live.busy and not comfy.live.offline
        assert comfy.busy and not comfy.offline
    finally:
        await comfy.close()


async def test_timeouts_on_history_and_queue_are_busy():
    def handler(request):
        raise httpx.ReadTimeout("slow")
    comfy = client_with(handler)
    try:
        with pytest.raises(ComfyBusy):
            await comfy.history("p1")
        assert comfy.live.busy and not comfy.live.offline
        with pytest.raises(ComfyBusy):
            await comfy.queue_state()
        assert comfy.live.busy and not comfy.live.offline
    finally:
        await comfy.close()


async def test_system_stats_timeout_stays_reachable_and_busy(fast_backoff):
    def handler(request):
        raise httpx.ReadTimeout("slow")
    comfy = client_with(handler)
    try:
        stats = await comfy.system_stats(fresh=True)
        assert stats == {}
        assert comfy.live.busy and not comfy.live.offline
        assert await comfy.is_up()
    finally:
        await comfy.close()


async def test_health_reports_busy_not_offline(config, fast_backoff):
    def handler(request):
        raise httpx.ReadTimeout("slow")
    comfy = client_with(handler)
    try:
        with TestClient(create_app(config, comfy=comfy, start_worker=False)) as client:
            health = client.get("/api/health").json()
            assert health["comfy"]["reachable"] is True
            assert health["comfy"]["busy"] is True
            assert not health["comfy"]["error"]
    finally:
        await comfy.close()


async def test_worker_has_no_banner_and_does_not_requeue_when_busy(store, worker, tagwf, comfy, fast_backoff, monkeypatch):
    import app.comfy.client as cc
    monkeypatch.setattr(cc, "BUSY_BACKOFF", (0, 0, 0, 0))
    calls = {"n": 0}

    async def flaky_run(graph, on_event=None, on_preview=None):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise ComfyBusy("busy")
        if on_event:
            on_event({"type": "queued", "prompt_id": "p1"})
        return [__import__("app.comfy.client", fromlist=["OutputImage"]).OutputImage("out.png")]

    comfy.run = flaky_run
    job = make_job(store, tagwf["id"], queue=True)
    await worker.tick()
    done = store.get_job(job["id"])
    assert done["status"] == "done"
    assert worker.unreachable is None
    assert calls["n"] == 3


# ---------- counting failures ----------

def test_flapping_failures_then_success_stays_online():
    clock = FakeClock()
    live = Liveness(clock=clock)
    live.ok()
    live.failed(nothing_listens=False)
    assert not live.offline
    live.failed(nothing_listens=False)
    assert not live.offline
    live.ok()
    assert not live.offline and not live.failing


def test_offline_needs_three_failures_spanning_fifteen_seconds():
    clock = FakeClock()
    live = Liveness(clock=clock)
    live.ok()
    live.failed(nothing_listens=False)
    clock.advance(5)
    live.failed(nothing_listens=False)
    clock.advance(5)
    live.failed(nothing_listens=False)
    assert not live.offline
    clock.advance(6)
    live.failed(nothing_listens=False)
    assert live.offline
    assert not live.busy


def test_refused_needs_two_failures_two_seconds_apart():
    clock = FakeClock()
    live = Liveness(clock=clock)
    live.ok()
    live.failed(nothing_listens=True, refused=True)
    assert not live.offline
    clock.advance(1.0)
    live.failed(nothing_listens=True, refused=True)
    assert not live.offline
    clock.advance(1.5)
    live.failed(nothing_listens=True, refused=True)
    assert live.offline


def test_never_seen_comfyui_is_offline_on_first_failure():
    live = Liveness(clock=FakeClock())
    assert not live.seen
    live.failed(nothing_listens=False)
    assert live.offline
    live2 = Liveness(clock=FakeClock())
    live2.failed(nothing_listens=True, refused=True)
    assert live2.offline


def test_websocket_activity_within_sixty_seconds_suppresses_failures():
    clock = FakeClock()
    live = Liveness(clock=clock)
    live.ok()
    with live.following():
        live.heard()
        clock.advance(10)
        live.failed(nothing_listens=False)
        assert live.busy and not live.offline
        assert live._failures == 0
        live.failed(nothing_listens=True, refused=True)
        assert live._failures == 1
    clock.advance(70)
    with live.following():
        live.failed(nothing_listens=False)
        assert live._failures == 2


def test_slow_check_does_not_reset_failure_count():
    clock = FakeClock()
    live = Liveness(clock=clock)
    live.ok()
    live.failed(nothing_listens=False)
    live.failed(nothing_listens=False)
    assert live._failures == 2
    live.waiting()
    assert live._failures == 2
    assert not live.busy and not live.offline
    clock.advance(16)
    live.failed(nothing_listens=False)
    assert live.offline


# ---------- the lost answer to /prompt ----------

async def test_prompt_found_in_queue_sends_only_once(fast_backoff):
    posts = []
    first = True

    def handler(request):
        nonlocal first
        if request.url.path == "/prompt" and request.method == "POST":
            body = json.loads(request.content.decode())
            posts.append(body)
            if first:
                first = False
                raise httpx.ReadTimeout("busy")
            return httpx.Response(200, json={"prompt_id": body["prompt_id"]})
        if request.url.path == "/queue":
            if posts:
                body = posts[0]
                return httpx.Response(200, json={"queue_running": [[1, body["prompt_id"], body["prompt"], {"client_id": "mine"}]], "queue_pending": []})
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        if request.url.path == "/history":
            return httpx.Response(200, json={})
        return httpx.Response(200, json={})

    comfy = client_with(handler, client_id="mine")
    try:
        got = await comfy.queue_prompt({"1": {"class_type": "A", "inputs": {}}})
        assert got == posts[0]["prompt_id"]
        assert len(posts) == 1
    finally:
        await comfy.close()


async def test_prompt_found_in_history_sends_only_once(fast_backoff):
    posts = []
    first = True

    def handler(request):
        nonlocal first
        if request.url.path == "/prompt" and request.method == "POST":
            body = json.loads(request.content.decode())
            posts.append(body)
            if first:
                first = False
                raise httpx.ReadTimeout("busy")
            return httpx.Response(200, json={"prompt_id": body["prompt_id"]})
        if request.url.path == "/queue":
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        if request.url.path == "/history":
            if posts and "max_items" in str(request.url):
                body = posts[0]
                return httpx.Response(200, json={"h1": {"prompt": [1, body["prompt_id"], body["prompt"], {"client_id": "mine"}]}})
            return httpx.Response(200, json={})
        return httpx.Response(200, json={})

    comfy = client_with(handler, client_id="mine")
    try:
        got = await comfy.queue_prompt({"1": {"class_type": "A", "inputs": {}}})
        assert got == posts[0]["prompt_id"]
        assert len(posts) == 1
    finally:
        await comfy.close()


async def test_prompt_absent_twice_resends_with_same_id(fast_backoff):
    posts = []
    first = True

    def handler(request):
        nonlocal first
        if request.url.path == "/prompt" and request.method == "POST":
            body = json.loads(request.content.decode())
            posts.append(body)
            if first:
                first = False
                raise httpx.ReadTimeout("busy")
            return httpx.Response(200, json={"prompt_id": body["prompt_id"]})
        if request.url.path == "/queue":
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        if request.url.path == "/history":
            return httpx.Response(200, json={})
        return httpx.Response(200, json={})

    comfy = client_with(handler, client_id="mine")
    try:
        got = await comfy.queue_prompt({"1": {"class_type": "A", "inputs": {}}})
        assert len(posts) == 2
        assert posts[0]["prompt_id"] == posts[1]["prompt_id"] == got
    finally:
        await comfy.close()


def test_server_chosen_ids_are_matched_by_client_id():
    comfy = ComfyClient("http://127.0.0.1:8188", client_id="mine")
    graph = {"1": {"class_type": "KSampler", "inputs": {"seed": 1}}}
    same = {"1": {"class_type": "KSampler", "inputs": {"seed": 1}, "extra": "x"}}
    item = [1, "server-id", same, {"client_id": "mine"}]
    assert comfy._match([item], "my-ref", graph) == "server-id"
    other = [1, "server-id", same, {"client_id": "other"}]
    assert comfy._match([other], "my-ref", graph) is None
    comfy._answered.add("server-id")
    assert comfy._match([item], "my-ref", graph) is None
    direct = [1, "my-ref", graph, {"client_id": "other"}]
    assert comfy._match([direct], "my-ref", graph) == "my-ref"


# ---------- the websocket dropping mid-run ----------

async def test_websocket_drop_finishes_via_history(fast_backoff):
    comfy = client_with(lambda request: httpx.Response(200, json={}))
    try:
        prompt_id = "p-drop"
        completed = {"status": {"completed": 1}, "outputs": {"1": {"images": []}}}
        async def fake_json(method, path, **kw):
            if path == "/queue":
                return {"queue_running": [], "queue_pending": []}
            if path.startswith("/history"):
                return {prompt_id: completed}
            raise AssertionError(path)
        comfy._json = fake_json
        events = []
        await comfy._resume("ws://x", prompt_id, events.append, None)
    finally:
        await comfy.close()


async def test_killed_server_while_resuming_raises_unreachable(fast_backoff):
    comfy = client_with(lambda request: httpx.Response(200, json={}))
    try:
        async def failing_json(method, path, **kw):
            raise ComfyUnreachable("down")
        comfy._json = failing_json
        comfy.live.ok()
        clock = FakeClock()
        comfy.live = Liveness(clock=clock)
        comfy.live.ok()
        # three failures over 16 s -> offline
        comfy.live.failed(nothing_listens=True, refused=True)
        clock.advance(1)
        comfy.live.failed(nothing_listens=True, refused=True)
        clock.advance(2)
        comfy.live.failed(nothing_listens=True, refused=True)
        assert comfy.live.offline
        with pytest.raises(ComfyUnreachable):
            await comfy._resume("ws://x", "p1", lambda e: None, None)
    finally:
        await comfy.close()


async def test_forgotten_prompt_raises_lost_and_worker_requeues_without_banner(store, worker, tagwf, comfy, fast_backoff, monkeypatch):
    import app.comfy.client as cc
    monkeypatch.setattr(cc, "LOST_CHECKS", 2)
    monkeypatch.setattr(cc, "RESUME_POLL_SECONDS", 0)
    client = client_with(lambda request: httpx.Response(200, json={}))
    try:
        async def empty_json(method, path, **kw):
            if path == "/queue":
                return {"queue_running": [], "queue_pending": []}
            if path.startswith("/history"):
                return {}
            raise AssertionError(path)
        client._json = empty_json
        client.live.ok()
        with pytest.raises(ComfyLost):
            await client._resume("ws://x", "p-missing", lambda e: None, None)
    finally:
        await client.close()
    # the worker treats a lost prompt as a requeue with no banner
    comfy.fail_with = ComfyLost("ComfyUI no longer has this image's prompt.")
    job = make_job(store, tagwf["id"], queue=True)
    await worker.tick()
    again = store.get_job(job["id"])
    assert again["status"] == "queued" and again["images"][0]["status"] == "pending"
    assert worker.unreachable is None


async def test_interrupted_while_disconnected_raises_interrupted():
    comfy = client_with(lambda request: httpx.Response(200, json={}))
    try:
        async def history_json(method, path, **kw):
            return {"p1": {"status": {"status_str": "error", "completed": 1, "messages": [["execution_interrupted", {}]]}, "outputs": {}}}
        comfy._json = history_json
        with pytest.raises(ComfyInterrupted):
            await comfy.outputs("p1")
    finally:
        await comfy.close()


# ---------- the worker waits out busyness ----------

async def test_worker_retries_busy_with_backoff_then_succeeds(store, worker, tagwf, comfy, monkeypatch):
    import app.comfy.client as cc
    import app.queue.worker as wm
    monkeypatch.setattr(cc, "BUSY_BACKOFF", (0, 0, 0))
    delays = []
    orig_sleep = asyncio.sleep

    async def fake_sleep(d):
        delays.append(d)
        await orig_sleep(0)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    attempts = {"n": 0}

    async def flaky_run(graph, on_event=None, on_preview=None):
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise ComfyBusy("busy")
        if on_event:
            on_event({"type": "queued", "prompt_id": "p1"})
        from app.comfy.client import OutputImage
        return [OutputImage("out.png")]

    comfy.run = flaky_run
    job = make_job(store, tagwf["id"], queue=True)
    await worker.tick()
    assert store.get_job(job["id"])["status"] == "done"
    assert attempts["n"] == 3
    assert delays and all(d == 0 for d in delays)


async def test_cancel_during_busy_backoff_sends_no_interrupt(store, worker, tagwf, comfy, monkeypatch):
    import app.comfy.client as cc
    monkeypatch.setattr(cc, "BUSY_BACKOFF", (0.05, 0.05, 0.05))
    gate = asyncio.Event()

    async def hanging_run(graph, on_event=None, on_preview=None):
        raise ComfyBusy("busy")

    comfy.run = hanging_run
    job = make_job(store, tagwf["id"], queue=True)
    ticking = asyncio.create_task(worker.tick())
    await asyncio.sleep(0.05)
    assert store.get_job(job["id"])["status"] in ("queued", "running")
    current = worker.current
    # no prompt was ever sent: nothing to name
    assert (current or {}).get("prompt_id") is None
    assert comfy.active_prompt is None
    await worker.cancel_job(job["id"])
    await asyncio.wait_for(ticking, 5)
    assert comfy.interrupted is False
    assert comfy.deleted == [] or all(ids is None or ids == [] for ids in comfy.deleted)
    final = store.get_job(job["id"])
    assert final["status"] == "cancelled"
