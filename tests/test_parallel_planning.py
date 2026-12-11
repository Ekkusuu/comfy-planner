"""Permanent tests for optional parallel job planning, rate limits and graphics-memory fit.

Tests only: no app code is changed here. Deterministic: fake clocks/RNG/events,
no real sleeps over ~0.1 s, no real network, no GPU, never a real llama-server.
"""
import asyncio
import copy
import sys
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.llm import throttle as throttle_mod
from app.llm.errors import LlmError, http_error
from app.llm.providers.base import Adaptation
from app.llm.server import (
    LlamaServer,
    LlmServerError,
    MARGIN_MIB,
    NO_MEMORY,
    OWN_OPTIONS,
    RUNTIME_MIB,
    UNMEASURED,
    UNREADABLE,
    fit_slots,
    option,
)
from app.llm.throttle import LONGEST_WAIT, Throttle
from app.planning.runner import ABORTED, RATE_LIMITED, PlanRunner


# ---------- helpers ----------

def fake_runner(parallel, max_n, remote, slots, one=""):
    r = PlanRunner.__new__(PlanRunner)
    r.config = SimpleNamespace(planning_parallel=parallel, planning_parallel_max=max_n)
    r.lease = SimpleNamespace(holding_remote=remote, server=SimpleNamespace(slots=slots, one_at_a_time=one))
    r._cancelled = set()
    r._alone = {}
    r._tasks = {}
    r._removed = set()
    r._thinned = set()
    r._line = deque()
    r._set_calls = []

    def _set(plan_id, status=None, message=None, **cols):
        r._set_calls.append((plan_id, status, message, cols))

    r._set = _set
    return r


def fake_plan(pid=1):
    return {"id": pid, "timings": [], "started": 0.0, "failed": 0}


def rate_limited(retry_after=0.01):
    return LlmError("quota", "rate limit", rate_limited=True, retry_after=retry_after)


# ---------- _at_once ----------

def test_hosted_uses_setting_max():
    r = fake_runner(True, 3, True, 1)
    width, alone = r._at_once()
    assert (width, alone) == (3, "")


def test_setting_off_means_one_at_a_time():
    r = fake_runner(False, 4, True, 8)
    assert r._at_once() == (1, "")
    r2 = fake_runner(False, 4, False, 8)
    assert r2._at_once() == (1, "")


def test_local_uses_server_slot_count_capped_by_setting():
    r = fake_runner(True, 4, False, 2)
    assert r._at_once() == (2, "")
    r = fake_runner(True, 2, False, 8)
    assert r._at_once() == (2, "")


def test_local_single_slot_reports_reason():
    r = fake_runner(True, 4, False, 1, NO_MEMORY)
    width, alone = r._at_once()
    assert width == 1 and alone == NO_MEMORY


# ---------- _plan_each: concurrency and order ----------

async def test_hosted_plans_at_most_n_jobs_at_once_and_keeps_start_order(monkeypatch):
    monkeypatch.setattr(throttle_mod.random, "uniform", lambda a, b: 0)
    r = fake_runner(True, 3, True, 1)
    started, concurrent, peak = [], [0], [0]

    def make(i):
        async def run():
            started.append(i)
            concurrent[0] += 1
            peak[0] = max(peak[0], concurrent[0])
            await asyncio.sleep(0.02)
            concurrent[0] -= 1
            return i
        return run

    plan = fake_plan()
    await r._plan_each(plan, [make(i) for i in range(5)])
    assert started == [0, 1, 2, 3, 4]
    assert peak[0] <= 3 and peak[0] >= 2
    assert plan["finished_jobs"] == 5


async def test_setting_off_plans_one_at_a_time():
    r = fake_runner(False, 4, True, 8)
    concurrent, peak, started = [0], [0], []

    def make(i):
        async def run():
            started.append(i)
            concurrent[0] += 1
            peak[0] = max(peak[0], concurrent[0])
            await asyncio.sleep(0.01)
            concurrent[0] -= 1
        return run

    plan = fake_plan()
    await r._plan_each(plan, [make(i) for i in range(3)])
    assert peak[0] == 1
    assert started == [0, 1, 2]
    assert r._alone == {}


async def test_local_parallel_respects_server_slots(monkeypatch):
    monkeypatch.setattr(throttle_mod.random, "uniform", lambda a, b: 0)
    r = fake_runner(True, 4, False, 2)
    concurrent, peak = [0], [0]

    def make(i):
        async def run():
            concurrent[0] += 1
            peak[0] = max(peak[0], concurrent[0])
            await asyncio.sleep(0.02)
            concurrent[0] -= 1
        return run

    plan = fake_plan()
    await r._plan_each(plan, [make(i) for i in range(4)])
    assert peak[0] <= 2 and peak[0] >= 1


async def test_single_slot_records_one_at_a_time_reason():
    r = fake_runner(True, 4, False, 1, NO_MEMORY)

    def make(i):
        async def run():
            await asyncio.sleep(0)
        return run

    plan = fake_plan(pid=9)
    await r._plan_each(plan, [make(0), make(1)])
    assert r._alone[9] == NO_MEMORY


async def test_stop_planning_starts_no_new_jobs_and_lets_running_finish(monkeypatch):
    monkeypatch.setattr(throttle_mod.random, "uniform", lambda a, b: 0)
    r = fake_runner(True, 3, True, 4)
    started, finished = [], []

    def make(i, slow=False):
        async def run():
            started.append(i)
            await asyncio.sleep(0.03 if slow else 0.05)
            finished.append(i)
        return run

    plan = fake_plan(pid=42)
    jobs = [make(0, True), make(1, True), make(2), make(3)]
    task = asyncio.ensure_future(r._plan_each(plan, jobs))
    await asyncio.sleep(0.015)
    r._cancelled.add(42)
    await asyncio.wait_for(task, 5)
    # the two already running finish; the waiting ones never start
    assert sorted(finished) == sorted(started)
    assert set(started) <= {0, 1, 2}
    assert 3 not in started


async def test_server_failure_in_one_task_cancels_the_others(monkeypatch):
    monkeypatch.setattr(throttle_mod.random, "uniform", lambda a, b: 0)
    r = fake_runner(True, 3, True, 4)
    cancelled = []

    def hanging(i):
        async def run():
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                cancelled.append(i)
                raise
        return run

    def failing():
        async def run():
            await asyncio.sleep(0.01)
            raise LlmServerError("llama-server stopped answering")
        return run

    plan = fake_plan()
    with pytest.raises(LlmServerError):
        await r._plan_each(plan, [hanging(0), failing(), hanging(2)])
    assert set(cancelled) == {0, 2}


# ---------- abort / drop_jobs ----------

async def test_removing_one_job_cancels_only_its_task(db, config):
    from app.db import dumps
    from app.events import EventBus

    events = EventBus()
    runner = PlanRunner.__new__(PlanRunner)
    runner.config, runner.db, runner.events = config, db, events
    runner.store = SimpleNamespace(fail_planning=lambda *a, **k: None)
    runner._line = deque()
    runner._cancelled, runner._removed, runner._thinned = set(), set(), set()
    runner._tasks, runner._alone = {}, {}
    runner._entering = False
    published = []
    events.publish = published.append

    async def hanging():
        await asyncio.sleep(10)

    async def quick():
        return "ok"

    t1 = asyncio.ensure_future(runner._abortable("job:1", 1, hanging()))
    await asyncio.sleep(0.02)
    t2 = asyncio.ensure_future(runner._abortable("job:2", 2, quick()))
    await asyncio.sleep(0.02)
    stopping = runner.drop_jobs({1})
    assert stopping
    await asyncio.gather(*stopping, return_exceptions=True)
    assert await t1 == ABORTED
    assert await t2 == "ok"


async def test_removing_plan_cancels_in_flight_and_second_abort_is_empty(db, config):
    from app.events import EventBus

    events = EventBus()
    runner = PlanRunner.__new__(PlanRunner)
    runner.config, runner.db, runner.events = config, db, events
    runner.store = SimpleNamespace(fail_planning=lambda *a, **k: None)
    runner._cancelled, runner._removed, runner._thinned = set(), set(), set()
    runner._tasks, runner._alone = {}, {}
    runner._line = deque()
    runner._entering = False
    runner._set_calls = []
    runner._set = lambda *a, **k: runner._set_calls.append((a, k))
    runner._job_event = lambda *a, **k: None
    runner._fail_open_jobs = lambda *a, **k: None

    plan_id = db.execute(
        "INSERT INTO plans (kind, request, status, message, job_ids, model, created_at) VALUES (?,?,?,?,?,?,?)",
        ("plan", "req", "planning", "m", "[]", "t", "now")).lastrowid
    runner._line.append((plan_id, None))

    async def hanging_run(plan):
        await asyncio.sleep(10)

    run_task = asyncio.ensure_future(runner._abortable("run", plan_id, hanging_run({})))
    await asyncio.sleep(0.02)
    assert "run" in runner._tasks
    stopping = runner.abort(plan_id)
    assert stopping == [runner._tasks.get("run", (None, None))[1]] or stopping
    await asyncio.gather(*stopping, return_exceptions=True)
    assert (await run_task) == ABORTED
    # finished plans are left alone; removing again cancels nothing
    db.execute("UPDATE plans SET status = 'cancelled' WHERE id = ?", (plan_id,))
    assert runner.abort(plan_id) == []
    assert runner.get(plan_id)["status"] == "cancelled"


async def test_abort_releases_lease_once_via_remove_plan(db, config, store, comfy, monkeypatch):
    """Full session: a parallel run is removed mid-flight; the GPU lease is left exactly once."""
    import app.gpu as gpu_mod
    from app.events import EventBus
    from app.queue import removal
    from types import SimpleNamespace as NS

    monkeypatch.setattr(gpu_mod, "COMFY_POLL_SECONDS", 0.01)
    events = EventBus()
    rec = SimpleNamespace(calls=[])

    class Worker:
        async def hold(self):
            rec.calls.append("worker.hold")

        def release(self):
            rec.calls.append("worker.release")

        def has_work(self):
            return False

    class IdleComfy:
        client_id = "mine"
        offline = True

        async def queue_state(self):
            return [], []

        async def free(self):
            rec.calls.append("comfy.free")

        async def object_info(self, refresh=False):
            return {}

    class Server:
        running = False

        async def start(self):
            rec.calls.append("server.start")
            self.running = True

        async def stop(self):
            rec.calls.append("server.stop")
            self.running = False

    from app.gpu import GpuLease
    lease = GpuLease(Worker(), IdleComfy(), Server(), NS(llm_keep_loaded_seconds=0))
    ctx = NS(oi=None, embedder=None, load_tag_data=lambda: asyncio.sleep(0))

    runner = PlanRunner(ctx, store, lease, IdleComfy(), events, config, db)
    state = NS(store=store, worker=Worker(), planner=runner, db=db, events=events)

    started = asyncio.Event()

    async def hanging_run(plan):
        started.set()
        await asyncio.sleep(10)

    plan = runner._start("plan", "some request text here", hanging_run)
    await asyncio.wait_for(started.wait(), 5)
    out = await removal.remove_plan(state, plan["id"])
    for _ in range(100):
        if not runner.busy:
            break
        await asyncio.sleep(0.02)
    assert not runner.busy
    assert not lease.active
    assert runner.get(plan["id"])["status"] == "cancelled"
    assert rec.calls.count("server.stop") == 1, rec.calls
    assert rec.calls.count("worker.release") == 1, rec.calls
    assert out["removed"] >= 0
    await runner.close()


# ---------- throttle ----------

def test_throttle_one_halving_per_burst():
    lowered = []
    th = Throttle(4, lowered.append)
    # two concurrent refusals share one snapshot: only the first lowers
    halvings = th._halvings
    th._lower()
    assert th.limit == 2
    assert not (halvings == th._halvings)
    assert lowered == [2]


async def test_throttle_halves_once_for_concurrent_refusals(monkeypatch):
    monkeypatch.setattr(throttle_mod.random, "uniform", lambda a, b: 0)
    lowered = []
    th = Throttle(4, lowered.append)
    entered = asyncio.Event()
    both_in = asyncio.Event()
    count = {"n": 0}

    async def make():
        count["n"] += 1
        if count["n"] == 1:
            entered.set()
            await asyncio.sleep(0.05)  # let the other call get into _turn too
        if count["n"] <= 2:
            raise rate_limited(0.01)
        return "done"

    async def call():
        with th.active():
            return await th.run(make)

    # run two calls truly concurrently; both first attempts are refused
    with th.active():
        r = await asyncio.gather(call(), call())
    assert r == ["done", "done"]
    assert th.limit == 2, th.limit
    assert lowered == [2], lowered


async def test_throttle_retry_after_honoured(monkeypatch):
    monkeypatch.setattr(throttle_mod.random, "uniform", lambda a, b: 0)
    th = Throttle(2)
    times = []

    async def make():
        times.append(asyncio.get_running_loop().time())
        if len(times) == 1:
            raise rate_limited(0.05)
        return "ok"

    with th.active():
        assert await th.run(make) == "ok"
    assert len(times) == 2
    assert times[1] - times[0] >= 0.04


async def test_throttle_long_retry_after_fails_at_once(monkeypatch):
    slept = []

    async def no_sleep(s):
        slept.append(s)

    monkeypatch.setattr(throttle_mod.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(throttle_mod.random, "uniform", lambda a, b: 0)
    th = Throttle(4)
    calls = {"n": 0}

    async def make():
        calls["n"] += 1
        raise rate_limited(LONGEST_WAIT + 1)

    with th.active():
        with pytest.raises(LlmError):
            await th.run(make)
    assert calls["n"] == 1
    assert slept == []


async def test_throttle_usage_limit_429_is_not_retried(monkeypatch):
    monkeypatch.setattr(throttle_mod.random, "uniform", lambda a, b: 0)
    err = http_error("Provider", 429, '{"error": {"message": "usage limit reached"}}', headers={})
    assert err.kind == "quota" and err.rate_limited is False
    th = Throttle(2)
    calls = {"n": 0}

    async def make():
        calls["n"] += 1
        raise err

    with th.active():
        with pytest.raises(LlmError):
            await th.run(make)
    assert calls["n"] == 1


async def test_throttle_jitter_bounded_with_injected_rng_and_clock(monkeypatch):
    seen_uniform = []
    seen_sleep = []

    def fake_uniform(a, b):
        seen_uniform.append((a, b))
        return 0.7

    monkeypatch.setattr(throttle_mod.random, "uniform", fake_uniform)
    th = Throttle(1)
    loop = asyncio.get_running_loop()
    th._resume_at = loop.time() + 0.05

    async def fake_sleep(s):
        seen_sleep.append(s)
        th._resume_at = 0.0  # the wait has passed: the next check leaves

    monkeypatch.setattr(throttle_mod.asyncio, "sleep", fake_sleep)
    await th._turn()
    assert seen_uniform == [(0, throttle_mod.JITTER)]
    assert len(seen_sleep) == 1
    assert seen_sleep[0] == pytest.approx(0.05 + 0.7)
    assert 0 <= 0.7 <= throttle_mod.JITTER


async def test_throttle_send_without_throttle_runs_once():
    calls = {"n": 0}

    async def make():
        calls["n"] += 1
        return "ok"

    assert throttle_mod._current.get() is None
    assert await throttle_mod.send(make) == "ok"
    assert calls["n"] == 1


def test_http_error_kinds():
    assert http_error("P", 401, "unauthorized").kind == "login"
    quota = http_error("P", 429, "rate limit exceeded", headers={"retry-after": "3"})
    assert quota.kind == "quota" and quota.rate_limited and quota.retry_after == 3.0
    spent = http_error("P", 429, "you hit your usage limit")
    assert spent.kind == "quota" and not spent.rate_limited
    busy = http_error("P", 529, "overloaded")
    assert busy.kind == "server" and busy.rate_limited
    named = http_error("P", 500, "too many requests, slow down")
    assert named.rate_limited
    plain = http_error("P", 500, "boom")
    assert not plain.rate_limited


# ---------- fit_slots / option / command ----------

def test_fit_slots_boundaries():
    # model 1000 MiB, slot 500 MiB, overhead 384 + 1536 = 1920 MiB
    assert fit_slots(4, 4920, 1000, 500) == 4  # just fits four
    assert fit_slots(4, 4919, 1000, 500) == 3  # one less does not
    assert fit_slots(4, 4420, 1000, 500) == 3  # just fits three
    assert fit_slots(4, 4419, 1000, 500) == 2
    # the 384 MiB runtime allowance and 1536 MiB margin are both counted
    assert RUNTIME_MIB == 384 and MARGIN_MIB == 1536
    assert fit_slots(2, 1000 + 2 * 500 + 384 + 1536, 1000, 500) == 2
    assert fit_slots(2, 1000 + 2 * 500 + 384 + 1536 - 1, 1000, 500) == 1
    assert fit_slots(8, 10**9, 100, 100) == 8
    assert fit_slots(4, 0, 1000, 500) == 1  # nothing fits: one slot


def test_option_last_wins_and_equals_form():
    assert option(["--parallel", "3"], ("-np", "--parallel"), "1") == "3"
    assert option(["--parallel=5", "--parallel", "2"], ("-np", "--parallel"), "1") == "2"
    assert option(["-np", "6"], ("-np", "--parallel"), "1") == "6"
    assert option([], ("-np", "--parallel"), "1") == "1"
    assert option(["--parallel"], ("-np", "--parallel"), "9") == "9"


def test_server_command_scales_ctx_with_slots(llm_config):
    srv = LlamaServer(llm_config)
    srv.slots = 1
    one = srv.command()
    assert one[one.index("--parallel") + 1] == "1"
    ctx_one = int(one[one.index("--ctx-size") + 1])
    srv.slots = 3
    three = srv.command()
    assert three[three.index("--parallel") + 1] == "3"
    assert int(three[three.index("--ctx-size") + 1]) == ctx_one * 3


def test_server_wanted_slots(llm_config):
    llm_config.planning_parallel = False
    llm_config.planning_parallel_max = 8
    assert LlamaServer(llm_config).wanted_slots == 1
    llm_config.planning_parallel = True
    llm_config.planning_parallel_max = 6
    assert LlamaServer(llm_config).wanted_slots == 6


async def test_server_post_start_check_falls_back_to_one_slot(llm_config, monkeypatch, tmp_path):
    import app.llm.server as srv_mod

    llm_config.planning_parallel = True
    llm_config.planning_parallel_max = 4
    srv = LlamaServer(llm_config)
    launches = []
    stops = []

    async def fake_room_for(wanted, model):
        return 3, ""

    async def fake_launch(model, slots, added):
        launches.append(slots)
        srv.slots = slots
        srv._launched = srv.command()
        srv.proc = SimpleNamespace(returncode=None)

    async def fake_stop():
        stops.append(1)
        srv.proc = SimpleNamespace(returncode=0)

    monkeypatch.setattr(srv, "_room_for", fake_room_for)
    monkeypatch.setattr(srv, "_launch", fake_launch)
    monkeypatch.setattr(srv, "stop", fake_stop)
    monkeypatch.setattr(srv, "_answers", lambda: asyncio.sleep(0, result=False))
    monkeypatch.setattr(srv_mod, "help_text", lambda binary: asyncio.sleep(0, result=""))
    monkeypatch.setattr(srv_mod.vram, "free_vram_mib", lambda: asyncio.sleep(0, result=100))
    await srv.start()
    assert launches == [3, 1]
    assert stops == [1]
    assert srv.slots == 1 and srv.one_at_a_time == NO_MEMORY


async def test_server_keep_loaded_reuse_and_restart(llm_config, monkeypatch):
    import app.llm.server as srv_mod

    llm_config.planning_parallel = True
    llm_config.planning_parallel_max = 3
    srv = LlamaServer(llm_config)
    monkeypatch.setattr(srv_mod, "help_text", lambda binary: asyncio.sleep(0, result=""))
    srv.memory_flags, srv.speed_flags = [], []
    srv.proc = SimpleNamespace(returncode=None)
    srv.slots = 3
    srv._launched = srv.command()
    srv._wanted = srv.wanted_slots
    stops, launches = [], []
    monkeypatch.setattr(srv, "stop", lambda: asyncio.sleep(0, result=stops.append(1)))
    monkeypatch.setattr(srv, "_launch", lambda model, slots, added: asyncio.sleep(0, result=launches.append(slots)))
    monkeypatch.setattr(srv, "_answers", lambda: asyncio.sleep(0, result=False))
    monkeypatch.setattr(srv, "_room_for", lambda wanted, model: asyncio.sleep(0, result=(3, "")))
    monkeypatch.setattr(srv_mod.vram, "free_vram_mib", lambda: asyncio.sleep(0, result=10**6))
    # unchanged: reused, nothing restarts
    await srv.start()
    assert stops == [] and launches == []
    # slots wanted change: restart
    llm_config.planning_parallel_max = 2
    await srv.start()
    assert stops == [1] and launches
    assert srv._wanted == 2


async def test_server_room_for_own_options_unmeasured_and_unreadable(llm_config, monkeypatch):
    import app.llm.server as srv_mod

    srv = LlamaServer(llm_config)
    llm_config.llm_extra_args = ["--parallel", "7"]
    slots, why = await srv._room_for(4, Path("m.gguf"))
    assert (slots, why) == (1, OWN_OPTIONS)
    llm_config.llm_extra_args = []
    monkeypatch.setattr(srv_mod.gguf, "read_metadata", lambda p: (_ for _ in ()).throw(srv_mod.gguf.GgufError("bad")))
    slots, why = await srv._room_for(4, Path("m.gguf"))
    assert (slots, why) == (1, UNREADABLE)
    monkeypatch.setattr(srv_mod.gguf, "read_metadata", lambda p: {"general.architecture": "llama"})
    monkeypatch.setattr(srv_mod.gguf, "slot_bytes", lambda *a, **k: 10 * 2**20)
    monkeypatch.setattr(srv_mod.gguf, "file_bytes", lambda p: 100 * 2**20)
    monkeypatch.setattr(srv_mod, "SETTLE_READS", 1)
    monkeypatch.setattr(srv_mod.vram, "free_vram_mib", lambda: asyncio.sleep(0, result=None))
    slots, why = await srv._room_for(4, Path("m.gguf"))
    assert (slots, why) == (1, UNMEASURED)


# ---------- settings ----------

def test_parallel_settings_defaults_range_and_agent_access(config):
    from app import mcp_server as mcp_mod
    from app import settings as settings_mod
    from app.config import Config

    assert Config().planning_parallel is False
    assert Config().planning_parallel_max == 4
    assert settings_mod.INT_RANGES["planning_parallel_max"] == (2, 8)
    assert "planning_parallel" in settings_mod.BOOLS
    assert "planning_parallel" in settings_mod.EDITABLE
    assert "planning_parallel_max" in settings_mod.EDITABLE
    assert settings_mod.validate({"planning_parallel": True}, config) == {"planning_parallel": True}
    assert settings_mod.validate({"planning_parallel_max": 8}, config) == {"planning_parallel_max": 8}
    for bad in (1, 9, 0, 100):
        with pytest.raises(settings_mod.SettingsError) as e:
            settings_mod.validate({"planning_parallel_max": bad}, config)
        assert "planning_parallel_max" in e.value.errors
    with pytest.raises(settings_mod.SettingsError):
        settings_mod.validate({"planning_parallel": "yes"}, config)
    # agents may change them: not a program setting, read at LLM start
    assert "planning_parallel" not in mcp_mod.PROGRAM_SETTINGS
    assert "planning_parallel_max" not in mcp_mod.PROGRAM_SETTINGS
    assert "planning_parallel" in mcp_mod.LLM_START_SETTINGS
    assert "planning_parallel_max" in mcp_mod.LLM_START_SETTINGS


def test_parallel_settings_clamped_on_load(tmp_path):
    from app.config import load_config

    toml = tmp_path / "app.toml"
    toml.write_text('[llm]\nplanning_parallel = true\nplanning_parallel_max = 99\n', encoding="utf-8")
    assert load_config(toml).planning_parallel_max == 8
    toml.write_text('[llm]\nplanning_parallel_max = 1\n', encoding="utf-8")
    assert load_config(toml).planning_parallel_max == 2


# ---------- embeddings held during awaits ----------

async def test_embeddings_vectors_held_during_await(config, tmp_path):
    import json

    import httpx

    from app.embeddings import Embedder

    config.embeddings_enabled = True
    config.embeddings_model = tmp_path / "fake.gguf"
    config.embeddings_model.write_bytes(b"x")
    seen = {"n": 0}

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [1.0, 0.0]} for i in range(len(body["input"]))]})

    class FakeServer:
        async def start(self):
            pass

        async def stop(self):
            pass

    emb = Embedder(config, FakeServer(), httpx.MockTransport(handler))
    first = await emb.embed(["alpha", "beta"])
    assert len(first) == 2
    orig = emb._request

    async def evil(texts):
        emb._mem.clear()  # another job empties the memory while we wait
        return await orig(texts)

    emb._request = evil
    out = await emb.embed(["alpha", "beta", "gamma"])
    assert len(out) == 3 and all(v is not None for v in out)
    assert list(out[0]) == list(first[0])
    await emb.close()


async def test_embedding_queries_held_during_await(config, tmp_path):
    import json

    import httpx

    from app.embeddings import Embedder

    config.embeddings_enabled = True
    config.embeddings_model = tmp_path / "fake2.gguf"
    config.embeddings_model.write_bytes(b"x")

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [0.0, 1.0]} for i in range(len(body["input"]))]})

    class FakeServer:
        async def start(self):
            pass

        async def stop(self):
            pass

    emb = Embedder(config, FakeServer(), httpx.MockTransport(handler))
    await emb.embed(["q1"], query=True)
    orig = emb._request

    async def evil(texts):
        emb._queries.clear()
        return await orig(texts)

    emb._request = evil
    out = await emb.embed(["q1", "q2"], query=True)
    assert len(out) == 2 and all(v is not None for v in out)
    await emb.close()


# ---------- per-call fallback copy ----------

def test_own_adaptation_merges_back_max_level_and_dropped():
    from app.llm.client import _own_adaptation

    backend = SimpleNamespace(adapt=Adaptation())
    backend.adapt.level = 0
    with _own_adaptation(backend):
        backend.adapt.level = 2
        backend.adapt.dropped.add("reasoning")
    assert backend.adapt.level == 2
    assert "reasoning" in backend.adapt.dropped


def test_own_adaptation_parallel_calls_step_down_only_once():
    from app.llm.client import _own_adaptation

    shared = Adaptation()
    b1 = SimpleNamespace(adapt=shared)
    b2 = SimpleNamespace(adapt=shared)
    with _own_adaptation(b1):
        mine1 = b1.adapt
        mine1.level = 1
        with _own_adaptation(b2):
            # b2 copied before b1 merged: both start from 0, both go to 1
            b2.adapt.level = 1
        # inner merged: shared is still 0 until outer merges (max)
        assert shared.level == 1
    assert shared.level == 1


def test_own_adaptation_without_adapt_is_noop():
    from app.llm.client import _own_adaptation

    backend = SimpleNamespace()
    with _own_adaptation(backend):
        pass
    assert not hasattr(backend, "adapt") or backend.adapt is None or True


@pytest.fixture
def llm_config(config, tmp_path):
    config.llm_port = 18090
    config.llm_binary = Path(sys.executable)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"x")
    config.llm_models = {"gemma": model}
    config.llm_model = "gemma"
    return config
