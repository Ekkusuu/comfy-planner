"""Deleting a Gallery folder stops the work still going into it (app/batch_routes.py DELETE /api/gallery/groups/{key}).

A folder is a batch ("b<plan id>") or a hand-made job with several images ("j<job id>"). Deleting one removes the jobs
being planned, waiting or running for it first (app/queue/removal.py stop_folder), waits for thumbnails being cut, then
moves the finished images to the Recycle Bin. Finished jobs, cards that were never queued and other batches stay.
Fake ComfyUI, fake Recycle Bin, no GPU, no network."""
import asyncio
import io
import json
import threading
from contextlib import asynccontextmanager

import httpx
import pytest
from PIL import Image as PILImage

from app.main import create_app
from tests.conftest import FIXTURES, TAGWF
from tests.test_gpu import FakeServer, Recorder
from tests.test_queue import make_job


@pytest.fixture
async def tagwf(library):
    from tests.conftest import import_fixture
    return await import_fixture(library, TAGWF)


def good_png() -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", (16, 16), (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


@asynccontextmanager
async def open_world(config, comfy, tmp_path, monkeypatch):
    """The whole app with a fake ComfyUI and a fake LLM server, plus an async HTTP client and the workflow id.
    Entered inside the test so lifespan setup and teardown run in the same task."""
    monkeypatch.setenv("CIVITAI_API_TOKEN", "")
    (tmp_path / "app.toml").write_text("[embeddings]\nenabled = false\n", encoding="utf-8")
    app = create_app(config, comfy=comfy, start_worker=False, llm_server=FakeServer(Recorder()),
                     config_path=tmp_path / "app.toml")
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            r = await client.post("/api/workflows/import", json={"path": str(FIXTURES / f"{TAGWF}.json")})
            assert r.status_code == 200, r.text
            yield app.state, client, comfy, r.json()["id"]


def make_batch(st, wf_id, *counts, queue=True):
    """Jobs with batch_id of a finished plan (so they form a Gallery folder); returns (plan_id, [job ids])."""
    plan = st.db.execute("INSERT INTO plans (kind, request, status, message, job_ids, model, created_at) VALUES "
                         "('plan','knights','done','m','[]','t','now')").lastrowid
    ids = []
    for n in counts:
        job = st.store.create_job(wf_id, n, {"prompts": ["a knight"]}, queue=queue)
        st.db.execute("UPDATE jobs SET batch_id = ?, plan_id = ? WHERE id = ?", (plan, plan, job["id"]))
        ids.append(job["id"])
    st.db.execute("UPDATE plans SET job_ids = ? WHERE id = ?", (json.dumps(ids), plan))
    return plan, ids


async def drain(st, limit=50):
    """Run queued jobs until none is left (never tick a paused worker: that tick would idle for POLL_SECONDS)."""
    for _ in range(limit):
        if st.worker.paused_by_user or st.store.next_queued() is None:
            return
        await st.worker.tick()
    raise AssertionError("the queue did not drain")


def files_of(st, plan):
    return {r["file_path"] for r in st.db.rows("SELECT file_path FROM images WHERE file_path IS NOT NULL AND job_id IN "
                                               "(SELECT id FROM jobs WHERE batch_id = ?)", (plan,))}


async def wait_for(pred, timeout=10):
    for _ in range(int(timeout / 0.02)):
        if pred():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out waiting")


# ---------- delete while generating ----------

async def test_delete_while_generating_interrupts_named_prompt_and_next_batch_runs(config, comfy, tmp_path, monkeypatch, tagwf):
    async with open_world(config, comfy, tmp_path, monkeypatch) as (st, client, comfy, wf_id):
        plan, (first_id, second_id) = make_batch(st, wf_id, 1, 1)
        other, _ = make_batch(st, wf_id, 1)
        await st.worker.tick()                              # one finished image in the folder
        comfy.gate = asyncio.Event()
        comfy.started.clear()
        task = asyncio.create_task(drain(st))
        await asyncio.wait_for(comfy.started.wait(), 5)
        prompt_id = (st.worker.current or {}).get("prompt_id")
        assert prompt_id

        r = await client.delete(f"/api/gallery/groups/b{plan}")

        assert r.status_code == 200 and r.json() == {"deleted": 1}
        assert comfy.deleted == [[prompt_id]] and comfy.interrupted   # the named prompt, not someone else's
        comfy.gate.set()
        await asyncio.wait_for(task, 10)
        await asyncio.sleep(0.05)
        assert st.groups.get(f"b{plan}")["count"] == 0             # the folder stays empty afterwards
        assert files_of(st, plan) == set()
        assert [p.relative_to(st.config.images_dir).as_posix() for p in st.config.images_dir.rglob("*.png")] == list(files_of(st, other))
        done = st.db.row("SELECT status, cleared_at FROM jobs WHERE id = ?", (first_id,))
        assert done["status"] == "done" and done["cleared_at"] is None  # the finished job stays
        stopped = st.db.row("SELECT status, cleared_at IS NOT NULL AS hidden FROM jobs WHERE id = ?", (second_id,))
        assert stopped["status"] == "cancelled" and stopped["hidden"]   # the running job is hidden
        assert st.groups.get(f"b{other}")["count"] == 1            # the next job of another batch ran
        await asyncio.sleep(0.1)


async def test_delete_with_rest_queued_and_paused_then_resume(config, comfy, tmp_path, monkeypatch, tagwf):
    async with open_world(config, comfy, tmp_path, monkeypatch) as (st, client, comfy, wf_id):
        plan, _ = make_batch(st, wf_id, 1, 2)
        await st.worker.tick()
        st.worker.pause()
        r = await client.delete(f"/api/gallery/groups/b{plan}")
        assert r.status_code == 200 and r.json() == {"deleted": 1}
        st.worker.resume()
        await drain(st)
        await asyncio.sleep(0.05)
        assert st.groups.get(f"b{plan}")["count"] == 0             # nothing arrived after the resume
        assert files_of(st, plan) == set()
        assert st.db.rows("SELECT id FROM images WHERE job_id IN (SELECT id FROM jobs WHERE batch_id = ?)", (plan,)) == []
        await asyncio.sleep(0.1)


# ---------- delete while planning ----------

async def test_delete_during_live_planning_run_cancels_run_and_frees_lease(config, comfy, tmp_path, monkeypatch, tagwf):
    async with open_world(config, comfy, tmp_path, monkeypatch) as (st, client, comfy, wf_id):
        made = []

        async def run(plan):
            made.append(st.store.create_planning_job("a dragon", 2, wf_id, {}, plan["id"], plan["id"])["id"])
            await asyncio.sleep(30)

        plan = st.planner._start("plan", "knights", run)
        await wait_for(lambda: made)
        assert st.planner.busy and st.lease.active and st.worker.held

        r = await client.delete(f"/api/gallery/groups/b{plan['id']}")

        assert r.status_code == 200 and r.json() == {"deleted": 0}
        await wait_for(lambda: not st.planner.busy and not st.lease.active and not st.worker.held)
        assert st.planner.get(plan["id"])["status"] == "cancelled"  # the run was cancelled
        assert st.db.row("SELECT id FROM jobs WHERE id = ?", (made[0],)) is None   # its planning card is gone
        assert st.db.rows("SELECT id FROM images WHERE job_id = ?", (made[0],)) == []
        queued = make_job(st.store, tagwf["id"], queue=True)       # the queue still works
        await drain(st)
        assert st.store.get_job(queued["id"])["status"] == "done"
        await asyncio.sleep(0.1)


# ---------- single-job folders and unknown keys ----------

async def test_delete_single_job_folder_while_running(config, comfy, tmp_path, monkeypatch, tagwf):
    async with open_world(config, comfy, tmp_path, monkeypatch) as (st, client, comfy, wf_id):
        job = st.store.create_job(wf_id, 3, {"prompts": ["solo"]}, queue=True)
        comfy.gate = asyncio.Event()
        comfy.gate.set()
        real_run = comfy.run

        async def gated_run(graph, on_event=None, on_preview=None):
            if len(comfy.graphs) >= 1:
                comfy.gate.clear()                     # the first image goes through, the second waits
            return await real_run(graph, on_event, on_preview)

        comfy.run = gated_run
        task = asyncio.create_task(drain(st))
        try:
            await wait_for(lambda: len(comfy.graphs) >= 2)
        finally:
            comfy.run = real_run
        prompt_id = (st.worker.current or {}).get("prompt_id")

        r = await client.delete(f"/api/gallery/groups/j{job['id']}")

        assert r.status_code == 200 and r.json() == {"deleted": 1}
        assert comfy.deleted == [[prompt_id]]
        comfy.gate.set()
        await asyncio.wait_for(task, 10)
        await asyncio.sleep(0.05)
        assert st.groups.get(f"j{job['id']}")["count"] == 0
        assert len(comfy.graphs) == 2                              # no further image started
        assert list(st.config.images_dir.rglob("*.png")) == []
        got = st.store.get_job(job["id"])
        assert got["status"] == "cancelled" and got["cleared_at"] is not None
        await asyncio.sleep(0.1)


async def test_unknown_folder_key_is_404_and_nothing_stops(config, comfy, tmp_path, monkeypatch, tagwf):
    async with open_world(config, comfy, tmp_path, monkeypatch) as (st, client, comfy, wf_id):
        job = make_job(st.store, tagwf["id"], queue=True)
        comfy.gate = asyncio.Event()
        task = asyncio.create_task(drain(st))
        await asyncio.wait_for(comfy.started.wait(), 5)

        assert (await client.delete("/api/gallery/groups/j999999")).status_code == 404
        assert (await client.delete("/api/gallery/groups/b999999")).status_code == 404
        assert (await client.delete("/api/gallery/groups/nope")).status_code == 404

        assert st.store.is_running(job["id"])                      # nothing was stopped
        assert not comfy.interrupted and comfy.deleted == []
        comfy.gate.set()
        await asyncio.wait_for(task, 10)
        assert st.store.get_job(job["id"])["status"] == "done"
        await asyncio.sleep(0.1)


# ---------- races: the picture on its way, the thumbnails ----------

async def test_delete_during_slow_view_leaves_no_file_and_no_row(config, comfy, tmp_path, monkeypatch, tagwf):
    import app.queue.worker as worker_mod
    monkeypatch.setattr(worker_mod, "STOP_WAIT_SECONDS", 0.3)       # slower than the removal waits
    async with open_world(config, comfy, tmp_path, monkeypatch) as (st, client, comfy, wf_id):
        plan, _ = make_batch(st, wf_id, 1)
        release = asyncio.Event()
        calls = {"n": 0}
        real_view = comfy.view

        async def slow_view(image):
            calls["n"] += 1
            await release.wait()
            return await real_view(image)

        comfy.view = slow_view
        task = asyncio.create_task(drain(st))
        await wait_for(lambda: calls["n"] >= 1)

        r = await client.delete(f"/api/gallery/groups/b{plan}")

        assert r.status_code == 200 and r.json() == {"deleted": 0}
        release.set()
        await asyncio.wait_for(task, 10)
        await asyncio.sleep(0.05)
        assert list(st.config.images_dir.rglob("*.png")) == []     # the late picture was thrown away
        assert st.db.rows("SELECT id FROM images WHERE job_id IN (SELECT id FROM jobs WHERE batch_id = ?)", (plan,)) == []
        assert st.groups.get(f"b{plan}")["count"] == 0
        await asyncio.sleep(0.1)


async def test_delete_while_thumbnail_is_cut_succeeds_and_leaves_no_thumbnail(config, comfy, tmp_path, monkeypatch, tagwf):
    import app.queue.worker as worker_mod
    async with open_world(config, comfy, tmp_path, monkeypatch) as (st, client, comfy, wf_id):
        plan, _ = make_batch(st, wf_id, 1)
        png = good_png()

        async def good_view(image):
            return png

        comfy.view = good_view
        reading, go = threading.Event(), threading.Event()
        real = worker_mod.make_thumbs

        def slow(config, image_id, source):
            with open(source, "rb"):                               # the picture stays open while decoded
                reading.set()
                assert go.wait(5)
            real(config, image_id, source)                         # the thumbnail lands after the decode

        worker_mod.make_thumbs = slow
        try:
            await st.worker.tick()
            await asyncio.to_thread(reading.wait, 5)
            delete = asyncio.create_task(client.delete(f"/api/gallery/groups/b{plan}"))
            await asyncio.sleep(0.05)
            go.set()
            r = await asyncio.wait_for(delete, 10)
        finally:
            worker_mod.make_thumbs = real
        assert r.status_code == 200 and r.json() == {"deleted": 1}
        assert list(st.config.thumbs_dir.glob("*.webp")) == []     # no thumbnail outlived its image
        assert list(st.config.images_dir.rglob("*.png")) == []
        assert st.groups.get(f"b{plan}")["count"] == 0
        await asyncio.sleep(0.1)


# ---------- what stays: cards, finished jobs, other batches, counts ----------

async def test_ready_draft_finished_jobs_and_other_batches_untouched(config, comfy, tmp_path, monkeypatch, tagwf):
    async with open_world(config, comfy, tmp_path, monkeypatch) as (st, client, comfy, wf_id):
        plan, (done_id, ready_id, draft_id, queued_id) = make_batch(st, wf_id, 1, 1, 1, 1, queue=False)
        st.store.queue_job(done_id)
        await st.worker.tick()
        st.db.execute("UPDATE jobs SET status = 'draft' WHERE id = ?", (draft_id,))
        st.store.queue_job(queued_id)
        other, _ = make_batch(st, wf_id, 1)

        r = await client.delete(f"/api/gallery/groups/b{plan}")

        assert r.status_code == 200 and r.json() == {"deleted": 1}
        assert st.store.get_job(done_id)["status"] == "done"       # finished jobs stay (their images don't)
        assert st.store.get_job(ready_id)["status"] == "ready"    # cards that were never queued stay
        assert st.store.get_job(draft_id)["status"] == "draft"
        assert st.db.row("SELECT id FROM jobs WHERE id = ?", (queued_id,)) is None
        assert st.groups.get(f"b{plan}")["count"] == 0
        await drain(st)                                            # the rest of the queue still works
        assert st.groups.get(f"b{other}")["count"] == 1            # other batches untouched
        assert len(comfy.graphs) == 2                              # done image + other batch only
        await asyncio.sleep(0.1)


async def test_count_matches_what_was_deleted(config, comfy, tmp_path, monkeypatch, tagwf, recycle_bin):
    async with open_world(config, comfy, tmp_path, monkeypatch) as (st, client, comfy, wf_id):
        plan, _ = make_batch(st, wf_id, 1, 1)
        empty, (empty_id,) = make_batch(st, wf_id, 1)
        assert st.groups.get(f"b{empty}")["count"] == 0            # a folder with no finished image yet

        r = await client.delete(f"/api/gallery/groups/b{empty}")

        assert r.status_code == 200 and r.json() == {"deleted": 0}
        assert st.db.row("SELECT id FROM jobs WHERE id = ?", (empty_id,)) is None
        await drain(st)
        assert st.groups.get(f"b{plan}")["count"] == 2

        r = await client.delete(f"/api/gallery/groups/b{plan}")

        assert r.status_code == 200 and r.json() == {"deleted": 2}  # the toast count is what went to the Bin
        assert len(recycle_bin.moved) == 2
        assert st.groups.get(f"b{plan}")["count"] == 0
        assert all(entry.get("key") != f"b{plan}" for entry in (await client.get("/api/gallery")).json()["entries"])
        await asyncio.sleep(0.1)
