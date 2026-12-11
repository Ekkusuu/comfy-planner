"""Remove in any state: one action for a job, a batch or a plan, whatever it is doing."""
import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.comfy.client import ComfyBusy, ComfyInterrupted
from app.main import create_app
from app.mcp_server import AgentApi, build_server
from app.queue import removal
from tests.conftest import TAGWF, import_fixture
from tests.test_queue import make_job


@pytest.fixture
async def tagwf(library):
    return await import_fixture(library, TAGWF)


@pytest.fixture
def app_client(config, comfy, tmp_path, monkeypatch):
    monkeypatch.setenv("CIVITAI_API_TOKEN", "")
    toml = tmp_path / "app.toml"
    toml.write_text("[embeddings]\nenabled = false\n", encoding="utf-8")
    flask = create_app(config, comfy=comfy, start_worker=False, config_path=toml)
    with TestClient(flask) as client:
        yield client


def job_state(store, job_id):
    return store.get_job(job_id, images=False)["status"]


# ---------- each state ----------

async def test_draft_and_ready_are_deleted(store, tagwf):
    draft = make_job(store, tagwf["id"], count=1, queue=False)
    assert store.remove_job(draft["id"]) == "deleted"
    with pytest.raises(KeyError):
        store.get_job(draft["id"])
    ready = make_job(store, tagwf["id"], count=1, queue=False)
    assert store.remove_job(ready["id"]) == "deleted"


async def test_queued_is_deleted(store, tagwf):
    job = make_job(store, tagwf["id"], queue=True)
    assert store.remove_job(job["id"]) == "deleted"
    with pytest.raises(KeyError):
        store.get_job(job["id"])


async def test_queued_with_images_is_hidden(store, tagwf):
    job = make_job(store, tagwf["id"], queue=True)
    image = store.get_job(job["id"])["images"][0]
    store.set_image(image["id"], "done", file_path="2026-01-01/1-1.png")
    assert store.remove_job(job["id"]) == "hidden"
    got = store.get_job(job["id"])
    assert got["status"] == "cancelled" and got["cleared_at"] is not None
    assert store.get_job(job["id"])["images"][0]["status"] == "done"


async def test_running_is_interrupted_with_named_prompt_then_hidden(store, worker, tagwf, comfy):
    job = make_job(store, tagwf["id"], count=1, queue=True)
    comfy.gate = asyncio.Event()
    ticking = asyncio.create_task(worker.tick())
    await asyncio.wait_for(comfy.started.wait(), 5)
    prompt_id = (worker.current or {}).get("prompt_id")
    assert prompt_id
    outcome = store.remove_job(job["id"])
    assert outcome == "stopped"
    await worker.interrupt_job(job["id"], wait=True)
    await asyncio.wait_for(ticking, 5)
    assert comfy.deleted == [[prompt_id]]
    assert comfy.interrupted
    got = store.get_job(job["id"])
    assert got["status"] == "cancelled" and got["cleared_at"] is not None
    assert await removal.remove_job(_state(store, worker), job["id"]) == {"id": job["id"], "removed": "gone"}


async def test_running_keeps_finished_images_and_next_job_runs(store, worker, tagwf, comfy):
    first = make_job(store, tagwf["id"], count=1, queue=True)
    second = make_job(store, tagwf["id"], count=1, queue=True)
    # run the first job to done
    await worker.tick()
    assert store.get_job(first["id"])["status"] == "done"
    # start the second and remove it while running
    comfy.gate = asyncio.Event()
    comfy.started.clear()
    ticking = asyncio.create_task(worker.tick())
    await asyncio.wait_for(comfy.started.wait(), 5)
    assert store.remove_job(second["id"]) == "stopped"
    await worker.interrupt_job(second["id"], wait=True)
    comfy.gate.set()
    await asyncio.wait_for(ticking, 5)
    kept = store.get_job(first["id"])
    assert kept["status"] == "done" and kept["images"][0]["status"] == "done"
    assert store.get_job(second["id"])["status"] == "cancelled"


async def test_planning_job_aborts_inflight_and_others_continue(store, db, config, library):
    from app.events import EventBus
    from app.planning.runner import PlanRunner

    events = EventBus()
    continued = []

    class Ctx:
        oi = None

        async def load_tag_data(self):
            pass

    class Lease:
        active = False

        def session(self, progress=None, stopped=None):
            from contextlib import asynccontextmanager

            @asynccontextmanager
            async def ctx():
                self.active = True
                try:
                    yield self
                finally:
                    self.active = False

            return ctx()

    class FakeComfy:
        async def object_info(self):
            return {}

    runner = PlanRunner(Ctx(), store, Lease(), FakeComfy(), events, config, db)
    wf_id = (await import_fixture(library, TAGWF))["id"]
    plan_id = db.execute("INSERT INTO plans (kind, request, status, message, job_ids, model, created_at) VALUES (?,?,?,?,?,?,?)",
                         ("plan", "req", "queued", "m", "[]", "t", "now")).lastrowid
    j1 = store.create_planning_job("one", 1, wf_id, {}, plan_id)
    j2 = store.create_planning_job("two", 1, wf_id, {}, plan_id)
    runner._line.append((plan_id, None))
    db.execute("UPDATE plans SET job_ids = ? WHERE id = ?", (__import__("json").dumps([j1["id"], j2["id"]]), plan_id))

    async def hanging():
        await asyncio.sleep(10)

    async def quick():
        continued.append(True)

    # j1 is in flight
    from app.planning.runner import ABORTED
    in_flight = asyncio.ensure_future(runner._abortable("job", j1["id"], hanging()))
    await asyncio.sleep(0.02)
    stopping = runner.drop_jobs({j1["id"]})
    assert stopping
    await asyncio.gather(*stopping, return_exceptions=True)
    result = await asyncio.gather(in_flight, return_exceptions=True)
    assert result == [ABORTED]
    # the other job still runs
    await runner._abortable("job", j2["id"], quick())
    assert continued == [True]
    await runner.close()


async def test_done_failed_cancelled_are_hidden(store, tagwf, db):
    done = make_job(store, tagwf["id"], queue=True)
    db.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (done["id"],))
    db.execute("UPDATE images SET status = 'done', file_path = 'x.png' WHERE job_id = ?", (done["id"],))
    assert store.remove_job(done["id"]) == "hidden"
    failed = make_job(store, tagwf["id"], queue=True)
    db.execute("UPDATE jobs SET status = 'failed', error = 'boom' WHERE id = ?", (failed["id"],))
    assert store.remove_job(failed["id"]) == "hidden"
    cancelled = make_job(store, tagwf["id"], queue=True)
    store.cancel_job(cancelled["id"])
    assert store.remove_job(cancelled["id"]) == "hidden"


# ---------- repeat, unknown ----------

async def test_repeat_remove_is_harmless(store, tagwf):
    job = make_job(store, tagwf["id"], queue=False)
    assert store.remove_job(job["id"]) == "deleted"
    assert store.remove_job(job["id"]) == "gone"
    done = make_job(store, tagwf["id"], queue=True)
    store.db.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (done["id"],))
    assert store.remove_job(done["id"]) == "hidden"
    assert store.remove_job(done["id"]) == "gone"


async def test_unknown_id_is_404(app_client):
    assert app_client.post("/api/jobs/999999/remove").status_code == 404
    assert app_client.post("/api/batches/999999/remove").status_code == 404
    assert app_client.post("/api/plans/999999/remove").status_code == 404


# ---------- batches and plans ----------

async def test_batch_remove_part_plan_queue_and_all(store, db, config, library):
    from app.events import EventBus
    from app.planning.runner import PlanRunner

    events = EventBus()

    class Ctx:
        oi = None

        async def load_tag_data(self):
            pass

    class Lease:
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def session(self, progress=None, stopped=None):
            yield self

    class FakeComfy:
        async def object_info(self):
            return {}

    class FakeWorker:
        async def interrupt_job(self, job_id, wait=False):
            pass

    import json
    runner = PlanRunner(Ctx(), store, Lease(), FakeComfy(), events, config, db)
    st = _state(store, FakeWorker(), runner, db, events)
    wf_id = (await import_fixture(library, TAGWF))["id"]
    # a batch is the plan's id: two ready cards (plan page) and one queued row (queue page)
    plan_id = db.execute("INSERT INTO plans (kind, request, status, message, job_ids, model, created_at) VALUES (?,?,?,?,?,?,?)",
                         ("plan", "req", "done", "m", "[]", "t", "now")).lastrowid
    # make jobs directly with batch_id
    for status in ("ready", "draft", "queued"):
        row = store.db.execute("INSERT INTO jobs (workflow_id, description, status, count, fields, issues, created_at, plan_id, batch_id) VALUES (?,?,?,?,?,?,?,?,?)",
                               (wf_id, "d", status, 1, "{}", "[]", "now", plan_id, plan_id)).lastrowid
        store.db.execute("INSERT INTO images (job_id, idx, status, seed, recipe, created_at) VALUES (?,?,?,?,?,?)",
                         (row, 1, "pending", 1, "{}", "now"))
    db.execute("UPDATE plans SET job_ids = (SELECT json_group_array(id) FROM jobs WHERE batch_id = ?) WHERE id = ?", (plan_id, plan_id))
    plan_part = await removal.remove_batch(st, plan_id, part="plan")
    assert plan_part["removed"] == 2
    queue_part = await removal.remove_batch(st, plan_id, part="queue")
    assert queue_part["removed"] == 1
    # all gone: repeat is harmless
    again = await removal.remove_batch(st, plan_id, part=None)
    assert again["removed"] == 0


async def test_plan_remove_stops_run_at_once(store, db, config, library):
    from app.events import EventBus
    from app.planning.runner import PlanRunner
    import app.gpu as gpu_mod

    events = EventBus()

    class Ctx:
        oi = None
        embedder = None

        async def load_tag_data(self):
            pass

    wf_id = (await import_fixture(library, TAGWF))["id"]

    class HoldWorker:
        async def hold(self):
            pass

        def release(self):
            pass

        def has_work(self):
            return False

    class OutsideComfy:
        client_id = "mine"
        offline = True

        async def queue_state(self):
            return ([("p", "other")], [])

        async def free(self):
            pass

    class Server:
        running = False

        async def start(self):
            self.running = True

        async def stop(self):
            self.running = False

    from types import SimpleNamespace
    orig_poll = gpu_mod.COMFY_POLL_SECONDS
    gpu_mod.COMFY_POLL_SECONDS = 0.01
    try:
        from app.gpu import GpuLease
        lease = GpuLease(HoldWorker(), OutsideComfy(), Server(), SimpleNamespace(llm_keep_loaded_seconds=0))
        runner = PlanRunner(Ctx(), store, lease, OutsideComfy(), events, config, db)

        async def hanging_run(plan):
            await asyncio.sleep(10)

        plan = runner._start("plan", "req", hanging_run)
        await asyncio.sleep(0.05)
        assert runner.busy
        out = await removal.remove_plan(_state(store, FakeInterruptWorker(), runner, db, events), plan["id"])
        assert out["removed"] >= 0
        for _ in range(100):
            if not runner.busy:
                break
            await asyncio.sleep(0.02)
        assert not runner.busy
        assert not lease.active
        assert runner.get(plan["id"])["status"] == "cancelled"
    finally:
        gpu_mod.COMFY_POLL_SECONDS = orig_poll
        await runner.close()


async def test_plan_remove_with_next_plan_starts_own_wait(store, db, config, library):
    from app.events import EventBus
    from app.planning.runner import PlanRunner
    import app.gpu as gpu_mod

    events = EventBus()

    class Ctx:
        oi = None
        embedder = None

        async def load_tag_data(self):
            pass

    class HoldWorker:
        async def hold(self):
            pass

        def release(self):
            pass

        def has_work(self):
            return False

    class OutsideComfy:
        client_id = "mine"
        offline = True

        async def queue_state(self):
            return ([("p", "other")], [])

        async def free(self):
            pass

    class Server:
        running = False

        async def start(self):
            pass

        async def stop(self):
            pass

    from types import SimpleNamespace
    orig_poll = gpu_mod.COMFY_POLL_SECONDS
    gpu_mod.COMFY_POLL_SECONDS = 0.01
    try:
        from app.gpu import GpuLease
        lease = GpuLease(HoldWorker(), OutsideComfy(), Server(), SimpleNamespace(llm_keep_loaded_seconds=0))
        runner = PlanRunner(Ctx(), store, lease, OutsideComfy(), events, config, db)
        seen = []

        async def hanging_run(plan):
            await asyncio.sleep(10)

        first = runner._start("plan", "one", hanging_run)
        second = runner._start("plan", "two", hanging_run)
        await asyncio.sleep(0.05)
        assert len(runner._line) == 2
        await removal.remove_plan(_state(store, FakeInterruptWorker(), runner, db, events), first["id"])
        for _ in range(100):
            if len(runner._line) == 1 and runner._line[0][0] == second["id"]:
                break
            await asyncio.sleep(0.02)
        assert runner._line[0][0] == second["id"]
        assert runner.get(first["id"])["status"] == "cancelled"
        await runner.close()
    finally:
        gpu_mod.COMFY_POLL_SECONDS = orig_poll


class _NoPlanner:
    def drop_jobs(self, job_ids):
        return []

    def abort(self, plan_id):
        return []


class FakeInterruptWorker:
    async def interrupt_job(self, job_id, wait=False):
        pass


def _state(store, worker, planner=None, db=None, events=None):
    from types import SimpleNamespace
    from app.events import EventBus
    return SimpleNamespace(store=store, worker=worker, planner=planner or _NoPlanner(), db=db or store.db,
                           events=events or EventBus())


# ---------- worker races ----------

async def test_remove_while_worker_checking_comfy_does_not_start_job(store, worker, tagwf, comfy):
    job = make_job(store, tagwf["id"], queue=True)
    checking = asyncio.Event()
    release = asyncio.Event()
    orig_is_up = comfy.is_up

    async def hanging_is_up():
        checking.set()
        await release.wait()
        return True

    comfy.is_up = hanging_is_up
    ticking = asyncio.create_task(worker.tick())
    await asyncio.wait_for(checking.wait(), 5)
    assert store.remove_job(job["id"]) == "deleted"
    release.set()
    await asyncio.wait_for(ticking, 5)
    assert store.db.row("SELECT 1 AS x FROM jobs WHERE id = ?", (job["id"],)) is None


async def test_remove_while_acquiring_gpu_does_not_start_image(store, worker, tagwf, comfy):
    job = make_job(store, tagwf["id"], queue=True)
    worker._released.clear()
    ticking = asyncio.create_task(worker.tick())
    await asyncio.sleep(0.02)
    assert store.remove_job(job["id"]) == "stopped"
    worker._released.set()
    await asyncio.wait_for(ticking, 5)
    assert comfy.graphs == []
    assert store.get_job(job["id"])["status"] == "cancelled"


async def test_remove_during_busy_retry_sends_no_interrupt(store, worker, tagwf, comfy, monkeypatch):
    import app.comfy.client as cc
    monkeypatch.setattr(cc, "BUSY_BACKOFF", (0.05, 0.05, 0.05))

    async def always_busy(graph, on_event=None, on_preview=None):
        raise ComfyBusy("busy")

    comfy.run = always_busy
    job = make_job(store, tagwf["id"], queue=True)
    ticking = asyncio.create_task(worker.tick())
    await asyncio.sleep(0.05)
    assert store.remove_job(job["id"]) == "stopped"
    await worker.interrupt_job(job["id"])
    await asyncio.wait_for(ticking, 5)
    assert comfy.interrupted is False
    assert comfy.deleted == []


async def test_cancelled_job_generates_no_more_images(store, worker, tagwf, comfy):
    job = make_job(store, tagwf["id"], count=2, queue=True)
    comfy.gate = asyncio.Event()
    ticking = asyncio.create_task(worker.tick())
    await asyncio.wait_for(comfy.started.wait(), 5)
    await worker.cancel_job(job["id"])
    comfy.gate.set()
    await asyncio.wait_for(ticking, 5)
    assert len(comfy.graphs) == 1
    final = store.get_job(job["id"])
    assert final["status"] == "cancelled"
    assert [i["status"] for i in final["images"]] == ["cancelled", "cancelled"]


async def test_late_cancel_does_not_hit_next_job(store, worker, tagwf, comfy):
    first = make_job(store, tagwf["id"], count=1, queue=True)
    second = make_job(store, tagwf["id"], count=1, queue=True)
    await worker.tick()
    assert store.get_job(first["id"])["status"] == "done"
    comfy.started.clear()
    comfy.gate = asyncio.Event()
    ticking = asyncio.create_task(worker.tick())
    await asyncio.wait_for(comfy.started.wait(), 5)
    # a late cancel for the finished job touches nothing running
    before = worker._run_task
    await worker.interrupt_job(first["id"])
    assert worker._run_task is before
    assert not before.done()
    comfy.gate.set()
    await asyncio.wait_for(ticking, 5)
    assert store.get_job(second["id"])["status"] == "done"


# ---------- shielded refresh ----------

async def test_cancelled_token_refresh_still_saves_rotated_token(tmp_path):
    import time
    from app.llm.auth.manager import LoginManager
    from app.llm.auth.oauth import Credentials

    class FakeStore:
        def __init__(self):
            self.data = {}

        def load(self, k):
            return self.data.get(k)

        def save(self, k, v):
            self.data[k] = v

        def delete(self, k):
            self.data.pop(k, None)

    store = FakeStore()
    creds = Credentials(access="OLD", refresh="REFRESH-OLD", expires_at=time.time() + 60, client_id="c1")
    store.save("login-test", creds.to_dict())

    class FakeFlow:
        label = "Test"

        async def refresh(self, http, creds):
            await asyncio.sleep(0.05)
            return Credentials(access="NEW", refresh="ROTATED", expires_at=time.time() + 3600, client_id="c1")

    mgr = LoginManager(store, http=None, flows={"test": FakeFlow()}, clock=time.time)
    task = asyncio.ensure_future(mgr.credentials("test"))
    await asyncio.sleep(0.01)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    await asyncio.sleep(0.1)
    saved = store.load("login-test")
    assert saved["access"] == "NEW" and saved["refresh"] == "ROTATED"


# ---------- MCP and files ----------

async def test_mcp_remove_job(app_client):
    from pathlib import Path
    from tests.conftest import FIXTURES
    wf_id = app_client.post("/api/workflows/import", json={"path": str(FIXTURES / "Tag T2I hires - reference.json")}).json()["id"]
    job = app_client.post("/api/jobs", json={"workflow_id": wf_id, "count": 1, "fields": {"prompts": ["a cat"]}}).json()
    api = AgentApi(app_client.app)
    server = build_server(api)
    try:
        out = await server.call_tool("remove_job", {"job_id": job["id"]})
        assert not getattr(out, "is_error", False)
        import json as js
        text = [c.text for c in out.content if getattr(c, "type", "") == "text"][0]
        assert js.loads(text)["removed"] in ("deleted", "hidden", "gone")
        again = await server.call_tool("remove_job", {"job_id": job["id"]})
        text2 = [c.text for c in again.content if getattr(c, "type", "") == "text"][0]
        assert js.loads(text2)["removed"] == "gone"
    finally:
        await api.close()


async def test_remove_never_deletes_image_files(store, worker, tagwf, config):
    job = make_job(store, tagwf["id"], queue=True)
    await worker.tick()
    done = store.get_job(job["id"])
    assert done["status"] == "done"
    path = config.images_dir / done["images"][0]["file_path"]
    assert path.is_file()
    outcome = store.remove_job(job["id"])
    assert outcome == "hidden"
    assert path.is_file()
    assert store.get_job(job["id"])["images"][0]["status"] == "done"
