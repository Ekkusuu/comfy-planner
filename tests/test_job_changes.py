"""The job list for the UI: whole once, then only what changed (JobStore.changes, GET /api/jobs/changes), and the cover id
each job row carries."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import create_app
from app.queue.jobs import JobStore
from tests.conftest import TAGWF, import_fixture


@pytest.fixture
async def tagwf(library):
    return await import_fixture(library, TAGWF)


def make(store, wf, count=1, **kw):
    return store.create_job(wf["id"], count, {"prompts": ["a quiet street"]}, **kw)


def finish_image(store, image_id):
    store.set_image(image_id, "done", file_path=f"x/{image_id}.png")


def test_the_first_answer_is_the_whole_list_then_nothing_until_something_changes(store, tagwf):
    job = make(store, tagwf)
    first = store.changes()
    assert first["full"] and [j["id"] for j in first["jobs"]] == [job["id"]] and first["gone"] == []
    again = store.changes(first["rev"])
    assert not again["full"] and again["jobs"] == [] and again["gone"] == [] and again["rev"] == first["rev"]


def test_only_the_jobs_written_since_come_back(store, tagwf):
    a, b = make(store, tagwf), make(store, tagwf, count=2)
    rev = store.changes()["rev"]

    c = make(store, tagwf)
    assert c["id"] > b["id"]                                      # the triggers don't disturb the new row's id
    out = store.changes(rev)
    assert [j["id"] for j in out["jobs"]] == [c["id"]] and out["jobs"][0]["image_counts"] == {"pending": 1}

    rev = out["rev"]
    store.queue_job(a["id"])
    out = store.changes(rev)
    assert [(j["id"], j["status"]) for j in out["jobs"]] == [(a["id"], "queued")]

    rev = out["rev"]
    finish_image(store, b["images"][1]["id"])                     # an image changes its job's counts
    out = store.changes(rev)
    assert [j["id"] for j in out["jobs"]] == [b["id"]] and out["jobs"][0]["image_counts"] == {"done": 1, "pending": 1}

    rev = out["rev"]
    store.db.execute("UPDATE jobs SET workflow_id = NULL WHERE id = ?", (a["id"],))      # written past the JobStore
    assert [j["id"] for j in store.changes(rev)["jobs"]] == [a["id"]]


def test_a_change_to_the_job_written_last_is_not_missed(store, tagwf):
    job = make(store, tagwf)
    rev = store.changes()["rev"]
    store.queue_job(job["id"])
    mid = store.changes(rev)
    store.cancel_job(job["id"])
    assert [j["status"] for j in store.changes(mid["rev"])["jobs"]] == ["cancelled"]


def test_deleted_jobs_are_named(store, tagwf):
    a, b = make(store, tagwf), make(store, tagwf)
    rev = store.changes()["rev"]
    store.delete_job(a["id"])
    out = store.changes(rev)
    assert out["gone"] == [a["id"]] and out["jobs"] == []
    assert [j["id"] for j in store.changes()["jobs"]] == [b["id"]]


async def test_deleting_images_updates_the_job_and_its_cover(store, tagwf):
    job = make(store, tagwf, count=3)
    ids = [i["id"] for i in job["images"]]
    assert store.changes()["jobs"][0]["cover_image_id"] is None
    finish_image(store, ids[2])
    finish_image(store, ids[1])
    first = store.changes()
    assert first["jobs"][0]["cover_image_id"] == ids[1]           # the first finished one by number, not by time
    await store.delete_images([store.get_image(ids[1])])
    out = store.changes(first["rev"])
    assert out["jobs"][0]["cover_image_id"] == ids[2] and out["jobs"][0]["image_counts"] == {"done": 1, "pending": 1}


def test_a_rev_from_another_run_gets_the_whole_list(db, config, library, tagwf, store):
    make(store, tagwf)
    rev = store.changes()["rev"]
    for since in ("", "nonsense", "ffffffff.1.2"):
        assert store.changes(since)["full"], since
    assert JobStore(db, config, library).changes(rev)["full"]     # as after a restart


def test_a_write_by_another_program_gets_the_whole_list(tmp_path, config, library):
    path = tmp_path / "own.db"
    store = JobStore(Database(path), config, library)
    rev = store.changes()["rev"]
    other = sqlite3.connect(path)
    other.execute("INSERT INTO plans (kind, status, created_at) VALUES ('plan', 'done', 'now')")
    other.commit()
    other.close()
    assert store.changes(rev)["full"]
    store.db.close()


def test_the_route_answers_changes(config, comfy):
    with TestClient(create_app(config, comfy=comfy, start_worker=False)) as client:
        first = client.get("/api/jobs/changes").json()
        assert first["full"] and first["jobs"] == []
        assert client.get(f"/api/jobs/changes?since={first['rev']}").json() == {"rev": first["rev"], "full": False, "jobs": [], "gone": []}
