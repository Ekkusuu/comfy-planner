"""Planning waits for ComfyUI's own queue: the GPU is shared, so an outside job goes first."""
import asyncio

import httpx
import pytest

from app.comfy.client import ComfyBusy, ComfyClient, ComfyError, ComfyUnreachable
from app.gpu import GpuLease, GpuWaitStopped, OUTSIDE_JOB_WAIT


@pytest.fixture
def fast_poll(monkeypatch):
    import app.gpu as gpu_mod
    monkeypatch.setattr(gpu_mod, "COMFY_POLL_SECONDS", 0.01)


class Recorder:
    def __init__(self):
        self.calls = []


class FakeWorker:
    def __init__(self, rec):
        self.rec = rec

    async def hold(self):
        self.rec.calls.append("worker.hold")

    def release(self):
        self.rec.calls.append("worker.release")


class FakeComfy:
    def __init__(self, rec, states, client_id="mine", offline=True):
        self.rec = rec
        self.states = list(states)
        self.client_id = client_id
        self.offline = offline

    async def queue_state(self):
        value = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        if isinstance(value, Exception):
            raise value
        return value

    async def free(self):
        self.rec.calls.append("comfy.free")


class FakeServer:
    def __init__(self, rec, running=False):
        self.rec = rec
        self.running = running

    async def start(self):
        self.rec.calls.append("server.start")
        self.running = True

    async def stop(self):
        self.rec.calls.append("server.stop")
        self.running = False


def local_config():
    from types import SimpleNamespace
    return SimpleNamespace(llm_keep_loaded_seconds=0)


def client_with(handler, client_id="mine"):
    comfy = ComfyClient("http://127.0.0.1:8188", client_id=client_id)
    comfy._http = httpx.AsyncClient(base_url=comfy.base_url, transport=httpx.MockTransport(handler))
    return comfy


# ---------- an outside job blocks the start ----------

async def test_outside_job_blocks_start_until_idle(fast_poll):
    rec = Recorder()
    comfy = FakeComfy(rec, [([("p1", "other")], []), ([("p1", "other")], []), ([], [])], client_id="mine")
    lease = GpuLease(FakeWorker(rec), comfy, FakeServer(rec), local_config())
    await lease.enter()
    assert rec.calls == ["worker.hold", "comfy.free", "server.start"]
    await lease._leave()


async def test_outside_reason_is_reported_once(fast_poll):
    rec = Recorder()
    comfy = FakeComfy(rec, [([("p1", "other")], []), ([("p1", "other")], []), ([], [])], client_id="mine")
    lease = GpuLease(FakeWorker(rec), comfy, FakeServer(rec), local_config())
    seen = []
    await lease.enter(progress=lambda stage, reason=None: seen.append((stage, reason)))
    outside = [r for _, r in seen if r == OUTSIDE_JOB_WAIT]
    assert len(outside) == 1
    assert seen[0] == ("waiting", None)
    await lease._leave()


async def test_own_job_uses_the_usual_wording(fast_poll):
    rec = Recorder()
    comfy = FakeComfy(rec, [([("p1", "mine")], []), ([("p1", "mine")], []), ([], [])], client_id="mine")
    lease = GpuLease(FakeWorker(rec), comfy, FakeServer(rec), local_config())
    seen = []
    await lease.enter(progress=lambda stage, reason=None: seen.append((stage, reason)))
    assert seen
    assert all(reason is None for _, reason in seen)
    await lease._leave()


# ---------- busy keeps waiting, off proceeds ----------

async def test_busy_timeouts_keep_waiting(fast_poll):
    rec = Recorder()
    comfy = FakeComfy(rec, [ComfyBusy("busy"), ComfyBusy("busy"), ([], [])], client_id="mine", offline=False)
    lease = GpuLease(FakeWorker(rec), comfy, FakeServer(rec), local_config())
    await lease.enter()
    assert rec.calls == ["worker.hold", "comfy.free", "server.start"]
    await lease._leave()


async def test_comfy_off_with_failed_connection_and_offline_proceeds(fast_poll):
    rec = Recorder()

    async def down():
        try:
            raise httpx.ConnectError("refused")
        except httpx.ConnectError as e:
            raise ComfyUnreachable("down") from e

    class DownComfy:
        client_id = "mine"
        offline = True

        async def queue_state(self):
            await down()

        async def free(self):
            rec.calls.append("comfy.free")

    lease = GpuLease(FakeWorker(rec), DownComfy(), FakeServer(rec), local_config())
    assert await lease._comfy_jobs() == []
    await lease.enter()
    assert "server.start" in rec.calls
    await lease._leave()


async def test_never_seen_comfyui_proceeds(fast_poll):
    rec = Recorder()

    class NoTracker:
        client_id = "mine"

        async def queue_state(self):
            raise ComfyUnreachable("down")

        async def free(self):
            rec.calls.append("comfy.free")

    lease = GpuLease(FakeWorker(rec), NoTracker(), FakeServer(rec), local_config())
    assert await lease._comfy_jobs() == []
    await lease.enter()
    assert "server.start" in rec.calls
    await lease._leave()


async def test_previously_seen_comfyui_proceeds_after_tracker_agrees(fast_poll):
    rec = Recorder()
    calls = {"n": 0}

    class SeenThenGone:
        client_id = "mine"
        offline = False

        async def queue_state(self):
            calls["n"] += 1
            if calls["n"] == 1:
                self.offline = False
                raise ComfyUnreachable("down")
            self.offline = True
            try:
                raise httpx.ConnectError("refused")
            except httpx.ConnectError as e:
                raise ComfyUnreachable("down") from e

        async def free(self):
            pass

    comfy = SeenThenGone()
    lease = GpuLease(FakeWorker(rec), comfy, FakeServer(rec), local_config())
    assert await lease._comfy_jobs() is None
    assert await lease._comfy_jobs() == []
    await lease.enter()
    await lease._leave()


# ---------- giving up while waiting ----------

async def test_cancel_while_waiting_starts_nothing_and_next_plan_runs(fast_poll):
    rec = Recorder()

    class SlowHold:
        async def hold(self):
            rec.calls.append("worker.hold")
            await asyncio.sleep(0.05)

        def release(self):
            rec.calls.append("worker.release")

    class IdleComfy:
        client_id = "mine"
        offline = True

        async def queue_state(self):
            return [], []

        async def free(self):
            rec.calls.append("comfy.free")

    lease = GpuLease(SlowHold(), IdleComfy(), FakeServer(rec), local_config())
    stopped = False
    task = asyncio.ensure_future(lease.enter(progress=lambda s, r=None: None, stopped=lambda: stopped))
    await asyncio.sleep(0.01)
    stopped = True
    with pytest.raises(GpuWaitStopped):
        await task
    assert "server.start" not in rec.calls
    assert not lease.active
    stopped = False
    await lease.enter(progress=lambda s, r=None: None, stopped=lambda: stopped)
    assert "server.start" in rec.calls
    await lease._leave()


async def test_cancel_during_hanging_request_does_not_hang(fast_poll):
    rec = Recorder()

    class HangingComfy:
        client_id = "mine"
        offline = True

        async def queue_state(self):
            await asyncio.sleep(10)
            return [], []

        async def free(self):
            pass

    lease = GpuLease(FakeWorker(rec), HangingComfy(), FakeServer(rec), local_config())
    stopped = False
    task = asyncio.ensure_future(lease.enter(progress=lambda s, r=None: None, stopped=lambda: stopped))
    await asyncio.sleep(0.05)
    stopped = True
    with pytest.raises(GpuWaitStopped):
        await asyncio.wait_for(task, 2)
    assert not lease.active


async def test_shutdown_while_waiting_releases_the_lock(fast_poll):
    rec = Recorder()

    class SlowHold:
        async def hold(self):
            await asyncio.sleep(10)

        def release(self):
            rec.calls.append("worker.release")

    class IdleComfy:
        client_id = "mine"
        offline = True

        async def queue_state(self):
            return [], []

        async def free(self):
            pass

    lease = GpuLease(SlowHold(), IdleComfy(), FakeServer(rec), local_config())
    task = asyncio.ensure_future(lease.enter())
    await asyncio.sleep(0.02)
    assert lease._lock.locked()
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, GpuWaitStopped):
        pass
    assert not lease._lock.locked()


# ---------- kept server, remote model, parsing ----------

async def test_kept_model_is_unloaded_when_outside_job_runs(fast_poll):
    rec = Recorder()
    comfy = FakeComfy(rec, [([("p1", "other")], []), ([], [])], client_id="mine")
    server = FakeServer(rec, running=True)
    from types import SimpleNamespace
    lease = GpuLease(FakeWorker(rec), comfy, server, SimpleNamespace(llm_keep_loaded_seconds=60))
    await lease.enter()
    assert rec.calls.index("server.stop") < rec.calls.index("server.start")
    await lease._leave()


async def test_remote_model_skips_the_wait(fast_poll):
    from types import SimpleNamespace
    from app.llm.connections import Active, Connection
    rec = Recorder()

    class NeverComfy:
        client_id = "mine"

        async def queue_state(self):
            raise AssertionError("must not ask ComfyUI")

        async def free(self):
            raise AssertionError("must not unload ComfyUI")

    class NeverServer:
        running = False

        async def start(self):
            raise AssertionError("must not start llama-server")

        async def stop(self):
            pass

    class NeverWorker:
        async def hold(self):
            raise AssertionError("must not hold the queue")

        def release(self):
            raise AssertionError("must not release the queue")

    active = Active(connection=Connection(vendor="openai", method="key"), model="gpt-4")
    assert not active.is_local
    lease = GpuLease(NeverWorker(), NeverComfy(), NeverServer(), SimpleNamespace(llm_keep_loaded_seconds=0, active=active))
    assert lease.remote
    seen = []
    await lease.enter(progress=lambda s, r=None: seen.append((s, r)))
    assert seen == []
    assert lease.active
    await lease._leave()
    assert not lease.active


async def test_queue_state_parses_client_ids_including_missing():
    def handler(request):
        assert request.url.path == "/queue"
        return httpx.Response(200, json={
            "queue_running": [[1, "p1", {"a": 1}, {"client_id": "mine"}], [2, "p2", {"a": 1}, {}], [3, "p3", {"a": 1}]],
            "queue_pending": [[4, "p4", {"a": 2}, {"client_id": "other"}]],
        })

    comfy = client_with(handler, client_id="mine")
    try:
        running, pending = await comfy.queue_state()
        assert running == [("p1", "mine"), ("p2", None), ("p3", None)]
        assert pending == [("p4", "other")]
    finally:
        await comfy.close()


async def test_unexpected_queue_answer_keeps_waiting(fast_poll):
    rec = Recorder()
    comfy = FakeComfy(rec, [ComfyError("bad"), ([], [])], client_id="mine")
    lease = GpuLease(FakeWorker(rec), comfy, FakeServer(rec), local_config())
    assert await lease._comfy_jobs() is None
    await lease.enter()
    assert "server.start" in rec.calls
    await lease._leave()
