"""Remove: one action for a job, a batch or a plan, whatever state it is in (see JobStore.remove_job for what each state gets).
Deleting a Gallery folder removes the work still going on for it the same way (stop_folder).

Everything that changes state happens first with nothing awaited, so neither the queue worker nor the planner can act on a job
that is half removed. Only then come the waits: for ComfyUI to be interrupted and for cancelled planning to end. Removing twice
is harmless, and no image file is ever touched. `st` is the app's state."""
import asyncio

ABORT_WAIT_SECONDS = 10.0       # how long a removal waits for cancelled planning to end (it ends by itself either way)
PARTS = {"plan": ("draft", "ready", "planning"), "queue": ("queued", "running", "done", "failed", "cancelled")}


async def remove_job(st, job_id: int) -> dict:
    """{"id", "removed": "deleted" | "hidden" | "gone"}. KeyError for a number that never was a job."""
    outcome = (await _remove(st, [job_id]))[job_id]
    return {"id": job_id, "removed": "hidden" if outcome == "stopped" else outcome}


async def remove_batch(st, batch_id: int, part: str | None = None) -> dict:
    """The batch's jobs: all of them, or with `part` only those of the Plan page ("plan": not queued yet) or of the Queue page
    ("queue"). Unless only the queue's are meant, the run still making the batch stops at once. {"removed", "deleted", "hidden"}."""
    st.planner.get(batch_id)        # a batch is named by its plan: KeyError (404) for an unknown one
    where, params = "batch_id = ?", [batch_id]
    if part:
        where += f" AND status IN ({','.join('?' * len(PARTS[part]))})"
        params += PARTS[part]
    ids = [r["id"] for r in st.db.rows(f"SELECT id FROM jobs WHERE {where} ORDER BY id", tuple(params))]
    return _counts(await _remove(st, ids, None if part == "queue" else batch_id))


async def remove_plan(st, plan_id: int) -> dict:
    """Stop the run at once if it is still going, and remove every job it made or planned. The plan record, plus the counts."""
    ids = set(st.planner.get(plan_id)["job_ids"])
    ids |= {r["id"] for r in st.db.rows("SELECT id FROM jobs WHERE plan_id = ? OR batch_id = ?", (plan_id, plan_id))}
    counts = _counts(await _remove(st, sorted(ids), plan_id))
    return {**st.planner.get(plan_id), **counts}


async def stop_folder(st, kind: str, number: int):
    """A Gallery folder is about to be deleted: remove the work that would still put images into it, so none arrives afterwards.
    That is the jobs being planned, waiting or running of a batch (kind "b", with the run still planning it) or of one job
    ("j"). Cards that were never queued and finished jobs stay."""
    column = "batch_id" if kind == "b" else "id"
    ids = [r["id"] for r in st.db.rows(f"SELECT id FROM jobs WHERE {column} = ? AND status IN ('planning', 'queued', 'running') "
                                       "ORDER BY id", (number,))]
    await _remove(st, ids, number if kind == "b" else None)
    # A picture ComfyUI had already made can still be on its way (a busy ComfyUI hands it over late, after the wait above or
    # after an earlier Stop): without its row the worker throws it away.
    st.db.execute(f"DELETE FROM images WHERE status = 'running' AND job_id IN (SELECT id FROM jobs WHERE {column} = ? "
                  "AND status = 'cancelled')", (number,))


def _counts(outcomes: dict[int, str]) -> dict:
    deleted = sum(o == "deleted" for o in outcomes.values())
    hidden = sum(o in ("hidden", "stopped") for o in outcomes.values())
    return {"removed": deleted + hidden, "deleted": deleted, "hidden": hidden}


async def _remove(st, ids: list[int], plan_id: int | None = None) -> dict[int, str]:
    # no await up to the events: see the module's first lines
    outcomes = {job_id: st.store.remove_job(job_id) for job_id in ids}
    stopping = st.planner.drop_jobs(set(ids))
    if plan_id is not None:
        stopping += st.planner.abort(plan_id)
    for job_id, outcome in outcomes.items():
        if outcome != "gone":
            st.events.publish({"type": "job", "job_id": job_id, "status": "removed"})
    for job_id, outcome in outcomes.items():
        if outcome == "stopped":
            await st.worker.interrupt_job(job_id, wait=True)
    if stopping:
        await asyncio.wait(stopping, timeout=ABORT_WAIT_SECONDS)
    return outcomes
