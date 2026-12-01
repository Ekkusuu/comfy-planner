"""Update now (app/self_update.py): download, checksum, allowed hosts, waiting for work, the hand-over to Setup and what the
next start says. GitHub and its file server are faked and Setup is never started: a stand-in records the command."""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import mcp_server, self_update
from app.main import create_app
from app.self_update import UpdateError, busy_reason, checksum_for, release_downloads, release_files, why_not
from app.version import __version__
from tests.conftest import FIXTURES, TAGWF, import_fixture

NEW = "9.9.9"
TAG = f"v{NEW}"
REPO = "Ekkusuu/comfy-planner"
NAME = f"ComfyPlanner-Setup-{NEW}.exe"
BYTES = b"MZ pretend setup " * 4096
ADDRESS = f"https://github.com/{REPO}/releases/download/{TAG}"
FILES = "https://release-assets.githubusercontent.com/files"


class FakeGitHub:
    """The release API, the download address and the file server it redirects to. Change the fields before a test's request."""

    def __init__(self):
        self.seen: list[str] = []
        self.setup = BYTES
        self.checksum = f"{hashlib.sha256(BYTES).hexdigest()}  {NAME}\n"
        self.assets = [self.asset(NAME, len(BYTES)), self.asset(f"{NAME}.sha256", 100)]
        self.redirect = FILES
        self.lost = False       # the connection drops when a file is asked for

    @staticmethod
    def asset(name: str, size: int, address: str = ADDRESS) -> dict:
        return {"name": name, "size": size, "browser_download_url": f"{address}/{name}"}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.seen.append(url)
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"tag_name": TAG, "html_url": f"https://github.com/{REPO}/releases/tag/{TAG}", "assets": self.assets})
        if self.lost:
            raise httpx.ConnectError("no network", request=request)
        if url.startswith(ADDRESS):
            return httpx.Response(302, headers={"location": f"{self.redirect}/{request.url.path.rsplit('/', 1)[-1]}"})
        if url == f"{FILES}/{NAME}.sha256":
            return httpx.Response(200, content=self.checksum.encode())
        if url == f"{FILES}/{NAME}":
            return httpx.Response(200, content=self.setup)
        return httpx.Response(404)

    def downloads(self, name: str = NAME) -> int:
        return self.seen.count(f"{ADDRESS}/{name}")


class FakeSetup:
    """Stands in for start_setup: records what would run. `code` is its exit code (None: still running)."""

    def __init__(self):
        self.runs: list[tuple[list[str], Path]] = []
        self.code: int | None = None
        self.refuses: str | None = None
        self.bytes = b""
        self.pid = 4242

    def __call__(self, args, folder):
        if self.refuses:
            raise OSError(self.refuses)
        self.runs.append((args, folder))
        self.bytes = Path(args[0]).read_bytes()
        return self

    def poll(self):
        return self.code


def installed_folder(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Comfy Planner.exe").write_bytes(b"exe")
    (folder / "unins000.exe").write_bytes(b"exe")
    return folder


@pytest.fixture
def rig(config, comfy, tmp_path, monkeypatch):
    """The app as an installed copy, with a fake GitHub, a stand-in for Setup and a switch for "work is going on"."""
    monkeypatch.setattr(self_update, "CHECK_SECONDS", 0.01)
    github, setup, work = FakeGitHub(), FakeSetup(), {"reason": ""}
    app = create_app(config, comfy=comfy, start_worker=False, update_transport=httpx.MockTransport(github), config_path=tmp_path / "app.toml")
    temp = tmp_path / "temp"
    temp.mkdir()
    with TestClient(app) as client:
        updater = app.state.updater
        updater.program_dir, updater.temp_dir, updater.launch = installed_folder(tmp_path / "Programs" / "Comfy Planner"), temp, setup
        updater.busy = lambda: work["reason"]
        yield SimpleNamespace(client=client, app=app, updater=updater, github=github, setup=setup, work=work, temp=temp, config=config)


def install(rig, when_idle=False, version=NEW) -> dict:
    response = rig.client.post("/api/update/install", json={"version": version, "when_idle": when_idle})
    assert response.status_code == 200, response.text
    return response.json()


def state(rig) -> dict:
    return rig.client.get("/api/update").json()


def wait_for(rig, *states, seconds=5) -> dict:
    end = time.monotonic() + seconds
    while (now := state(rig))["state"] not in states:
        assert time.monotonic() < end, f"still {now}"
        time.sleep(0.01)
    return now


def handed_over(rig):
    end = time.monotonic() + 5
    while not rig.setup.runs:
        assert time.monotonic() < end, state(rig)
        time.sleep(0.01)


def assert_nothing_left(rig):
    assert list(rig.temp.iterdir()) == []
    assert not (rig.config.data_dir / self_update.MARKER).exists()
    assert rig.app.state.worker.closing is False


# ---------- the whole way ----------

def test_the_setup_is_downloaded_checked_and_started(rig):
    assert state(rig) == {"can_update": True, "why_not": "", "state": "idle", "version": "", "url": "", "received": 0, "total": 0, "busy": "", "error": ""}
    assert install(rig)["state"] == "downloading"
    handed_over(rig)
    now = state(rig)
    assert now["state"] == "installing" and now["version"] == NEW and now["received"] == now["total"] == len(BYTES)

    args, folder = rig.setup.runs[0]
    assert folder.parent == rig.temp and folder.name.startswith(self_update.FOLDER_PREFIX)
    assert args[0] == str(folder / NAME) and rig.setup.bytes == BYTES
    assert args[1:8] == ["/SP-", "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL", "/FORCECLOSEAPPLICATIONS", "/UPDATE=1"]
    assert args[8:] == [f"/SERVERPID={os.getpid()}", f"/DIR={rig.updater.program_dir}",
                        f"/LOG={rig.config.data_dir / 'logs' / 'update-setup.log'}"]
    marker = json.loads((rig.config.data_dir / self_update.MARKER).read_text(encoding="utf-8"))
    assert marker == {"from": __version__, "to": NEW, "url": f"https://github.com/{REPO}/releases/tag/{TAG}"}
    assert rig.app.state.worker.closing is True
    assert "starting Setup" in (rig.config.data_dir / "logs" / "planner.log").read_text(encoding="utf-8")


def test_while_setup_takes_over_the_app_refuses_changes(rig):
    install(rig)
    handed_over(rig)
    for method, path, body in [("post", "/api/queue/resume", None), ("post", "/api/plan", {"request": "x"}), ("put", "/api/config", {})]:
        response = rig.client.request(method, path, json=body)
        assert response.status_code == 503 and "closing to install an update" in response.json()["detail"], path
    assert rig.client.get("/api/health").status_code == 200
    for path in ("/api/update/cancel", "/api/update/install"):        # a second try can't start either
        assert rig.client.post(path, json={"version": NEW}).status_code == 503
    assert len(rig.setup.runs) == 1


def test_progress_is_published_as_events(rig):
    events = rig.app.state.events.subscribe()
    install(rig)
    handed_over(rig)
    seen = []
    while not events.empty():
        event = events.get_nowait()
        if event["type"] == "update":
            seen.append((event["update"]["state"], event["update"]["received"]))
    assert seen[0] == ("downloading", 0) and ("downloading", len(BYTES)) in seen and seen[-1][0] == "installing"


# ---------- what is refused ----------

def test_a_download_that_does_not_match_the_checksum_is_deleted(rig):
    rig.github.setup = BYTES[:-1] + b"?"
    install(rig)
    now = wait_for(rig, "failed")
    assert "checksum" in now["error"] and "release page" in now["error"]
    assert rig.setup.runs == []
    assert_nothing_left(rig)


def test_a_download_of_the_wrong_size_is_deleted(rig):
    rig.github.setup = BYTES + b"more"
    install(rig)
    assert "bigger than expected" in wait_for(rig, "failed")["error"]
    assert rig.setup.runs == []
    assert_nothing_left(rig)


@pytest.mark.parametrize("address", [
    "https://evil.example/Ekkusuu/comfy-planner/releases/download/v9.9.9",
    "http://github.com/Ekkusuu/comfy-planner/releases/download/v9.9.9",
    "https://github.com/someone/else/releases/download/v9.9.9",
    "https://github.com/Ekkusuu/comfy-planner/releases/download/v1.0.0",
    "https://github.com.evil.example/Ekkusuu/comfy-planner/releases/download/v9.9.9",
])
@pytest.mark.parametrize("which", [0, 1])
def test_an_asset_address_outside_the_release_is_never_asked(rig, address, which):
    name = rig.github.assets[which]["name"]
    rig.github.assets[which] = rig.github.asset(name, len(BYTES), address)
    install(rig)
    assert "outside its GitHub page" in wait_for(rig, "failed")["error"]
    assert all(url.startswith("https://api.github.com/") for url in rig.github.seen)
    assert_nothing_left(rig)


@pytest.mark.parametrize("target", ["https://evil.example/files", "http://release-assets.githubusercontent.com/files",
                                    "https://github.com/someone/else/releases/download/v9.9.9"])
def test_a_redirect_to_another_host_is_not_followed(rig, target):
    rig.github.redirect = target
    install(rig)
    assert "not one of the allowed download sites" in wait_for(rig, "failed")["error"]
    assert not any(url.startswith(target) for url in rig.github.seen if not url.startswith(ADDRESS))
    assert rig.setup.runs == []
    assert_nothing_left(rig)


@pytest.mark.parametrize("missing", [0, 1])
def test_a_release_without_its_files_says_so(rig, missing):
    del rig.github.assets[missing]
    install(rig)
    error = wait_for(rig, "failed")["error"]
    assert "has no ComfyPlanner-Setup-9.9.9.exe" in error and "Retry later" in error
    assert_nothing_left(rig)


def test_a_lost_connection_says_what_to_do(rig):
    rig.github.lost = True
    install(rig)
    assert "Check your internet connection" in wait_for(rig, "failed")["error"]
    assert_nothing_left(rig)
    rig.github.lost = False             # and the next try works
    install(rig)
    handed_over(rig)


def test_an_unreadable_checksum_file_stops_the_update(rig):
    rig.github.checksum = "<html>not found</html>"
    install(rig)
    assert "checksum file can't be read" in wait_for(rig, "failed")["error"]
    assert rig.github.downloads() == 0
    assert_nothing_left(rig)


def test_only_the_offered_version_is_installed(rig):
    now = install(rig, version="9.0.0")        # a newer one came out since this was offered
    assert now["state"] == "failed" and f"Version {NEW} has been released since" in now["error"]
    assert now["version"] == NEW and rig.setup.runs == [] and rig.github.downloads() == 0
    install(rig, version=now["version"])       # what Retry sends
    handed_over(rig)


def test_nothing_is_installed_when_there_is_no_newer_version(rig):
    rig.updater.current = NEW
    now = install(rig)
    assert now["state"] == "failed" and "not on offer any more" in now["error"]
    assert rig.setup.runs == [] and rig.github.downloads() == 0


def test_a_checkout_cannot_update_itself(rig, tmp_path):
    rig.updater.program_dir = tmp_path / "checkout"
    (rig.updater.program_dir / ".git").mkdir(parents=True)
    now = state(rig)
    assert now["can_update"] is False and "source checkout" in now["why_not"]
    response = rig.client.post("/api/update/install", json={"version": NEW})
    assert response.status_code == 409 and "source checkout" in response.json()["detail"]
    assert rig.github.seen == [] and rig.setup.runs == []


def test_the_repository_this_runs_from_counts_as_a_checkout(config, comfy, tmp_path):
    with TestClient(create_app(config, comfy=comfy, start_worker=False, config_path=tmp_path / "app.toml")) as client:
        answer = client.get("/api/update").json()
    assert answer["can_update"] is False and answer["why_not"]


def test_why_not(tmp_path, monkeypatch):
    folder = installed_folder(tmp_path / "app")
    assert why_not(folder) == ""
    (folder / "unins000.exe").unlink()
    assert "wasn't installed with Setup" in why_not(folder)
    (folder / "unins001.exe").write_bytes(b"x")
    assert why_not(folder) == ""
    (folder / ".git").mkdir()
    assert "checkout" in why_not(folder)
    monkeypatch.setattr(self_update.sys, "platform", "linux")
    assert "Windows" in why_not(folder)


# ---------- work in progress ----------

def test_work_in_progress_is_asked_about_before_anything_is_downloaded(rig):
    rig.work["reason"] = "A job is generating."
    now = install(rig)
    assert now["state"] == "busy" and now["busy"] == "A job is generating." and now["version"] == NEW
    assert rig.github.downloads() == 0 and rig.setup.runs == []
    assert rig.app.state.worker.closing is False


def test_an_update_that_waits_goes_ahead_once_the_queue_is_idle(rig):
    rig.work["reason"] = "A job is generating."
    install(rig)
    install(rig, when_idle=True)
    now = wait_for(rig, "waiting")
    assert now["busy"] == "A job is generating."
    time.sleep(0.1)
    assert rig.setup.runs == []
    rig.work["reason"] = "A plan is running."
    end = time.monotonic() + 5
    while state(rig)["busy"] != "A plan is running.":
        assert time.monotonic() < end
        time.sleep(0.01)
    rig.work["reason"] = ""
    handed_over(rig)
    assert rig.github.downloads() == 1


def test_work_that_starts_during_the_download_is_not_cut_off(rig):
    answers = iter(["", "A plan is running."])       # idle at the click, busy once the download is done
    rig.updater.busy = lambda: next(answers, rig.work["reason"])
    rig.work["reason"] = "A plan is running."
    install(rig)
    wait_for(rig, "busy")
    assert rig.setup.runs == [] and rig.github.downloads() == 1
    assert len(list(rig.temp.iterdir())) == 1          # the checked file is kept for the answer
    rig.work["reason"] = ""
    install(rig, when_idle=True)
    handed_over(rig)
    assert rig.github.downloads() == 1


@pytest.mark.parametrize("when_idle", [False, True])
def test_cancel_removes_the_download(rig, when_idle):
    answers = iter([""] if not when_idle else [])
    rig.updater.busy = lambda: next(answers, "A job is generating.")
    install(rig, when_idle=when_idle)
    wait_for(rig, "waiting" if when_idle else "busy")
    assert len(list(rig.temp.iterdir())) == 1
    answer = rig.client.post("/api/update/cancel").json()
    assert answer["state"] == "idle" and answer["version"] == ""
    assert rig.setup.runs == []
    assert_nothing_left(rig)


def test_busy_reason():
    def app_state(current=None, running=False, plan=False, card=False, downloads=False, queued=False, unreachable=None):
        worker = SimpleNamespace(current=current, has_work=lambda: queued, unreachable=unreachable)
        return SimpleNamespace(worker=worker, db=SimpleNamespace(row=lambda sql: {"x": 1} if running else None),
                               planner=SimpleNamespace(busy=plan), builder=SimpleNamespace(busy=card), setup=SimpleNamespace(running=downloads))
    assert busy_reason(app_state()) == ""
    assert busy_reason(app_state(current={"job_id": 1})) == busy_reason(app_state(running=True)) == "A job is generating."
    assert busy_reason(app_state(plan=True)) == "A plan is running."
    assert busy_reason(app_state(card=True)) == "A card is being built."
    assert busy_reason(app_state(downloads=True)) == "Setup is downloading files."
    assert busy_reason(app_state(queued=True)) == "Jobs are waiting in the queue."
    assert busy_reason(app_state(queued=True, unreachable="ComfyUI is off")) == ""      # nothing would start: the jobs keep


def test_waiting_jobs_count_until_the_queue_is_paused(rig):
    st = rig.app.state
    workflow = rig.client.portal.call(st.library.import_path, FIXTURES / f"{TAGWF}.json")
    assert busy_reason(st) == ""
    st.store.create_job(workflow["id"], 1, {"prompts": ["1girl, solo"]}, queue=True)
    assert busy_reason(st) == "Jobs are waiting in the queue."
    st.worker.pause()
    assert busy_reason(st) == ""


async def test_a_closing_worker_starts_no_job(worker, library, store, comfy):
    workflow = await import_fixture(library, TAGWF)
    job = store.create_job(workflow["id"], 1, {"prompts": ["1girl, solo"]}, queue=True)
    worker.closing = True
    worker.wake()
    await worker.tick()
    assert comfy.graphs == [] and store.get_job(job["id"])["status"] == "queued"
    worker.closing = False
    await worker.tick()
    assert store.get_job(job["id"])["status"] == "done"


# ---------- Setup ----------

def test_setup_that_cannot_start_leaves_nothing_behind(rig):
    rig.setup.refuses = "blocked by antivirus"
    install(rig)
    error = wait_for(rig, "failed")["error"]
    assert "couldn't be started" in error and "blocked by antivirus" in error and "release page" in error
    assert_nothing_left(rig)


def test_setup_that_stops_while_the_app_is_still_here_is_a_failure(rig):
    rig.setup.code = 7
    install(rig)
    error = wait_for(rig, "failed")["error"]
    assert "exit code 7" in error and "update-setup.log" in error
    assert_nothing_left(rig)
    assert rig.client.post("/api/queue/resume").status_code == 200       # the app takes changes again
    assert rig.client.post("/api/update/cancel").json()["state"] == "idle"


def test_a_file_changed_after_the_check_is_not_started(rig, monkeypatch):
    monkeypatch.setattr(self_update, "sha256_file", lambda path: "0" * 64)
    install(rig)
    assert "changed after it was checked" in wait_for(rig, "failed")["error"]
    assert rig.setup.runs == []
    assert_nothing_left(rig)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process trees")
def test_the_started_program_survives_the_end_of_the_apps_process_tree(tmp_path):
    """The launcher stops the server with `taskkill /T /F`. What start_setup starts must not be part of that tree."""
    done = tmp_path / "done.txt"
    program = tmp_path / "program.py"
    program.write_text("import sys, time\ntime.sleep(3)\nopen(sys.argv[1], 'w').write('alive')\n", encoding="utf-8")
    server = tmp_path / "server.py"
    server.write_text("import sys, time\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n"
                      "from app.self_update import start_setup\n"
                      "p = start_setup([sys.executable, sys.argv[2], sys.argv[3]], Path(sys.argv[2]).parent)\n"
                      "assert p.poll() is None\nprint(p.pid, flush=True)\ntime.sleep(60)\n", encoding="utf-8")
    root = Path(self_update.__file__).resolve().parent.parent
    parent = subprocess.Popen([sys.executable, str(server), str(root), str(program), str(done)], stdout=subprocess.PIPE, text=True)
    try:
        assert parent.stdout.readline().strip().isdigit()
        subprocess.run(["taskkill", "/PID", str(parent.pid), "/T", "/F"], capture_output=True, check=True)
        parent.wait(10)
        end = time.monotonic() + 20
        while not (done.exists() and done.read_text() == "alive"):
            assert time.monotonic() < end, "the started program was ended with its starter"
            time.sleep(0.1)
    finally:
        if parent.poll() is None:
            parent.kill()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process handles")
def test_the_exit_code_of_a_started_program_is_seen(tmp_path):
    program = self_update.start_setup([sys.executable, "-c", "import time; time.sleep(1); raise SystemExit(7)"], tmp_path)
    end = time.monotonic() + 20
    while (code := program.poll()) is None:
        assert time.monotonic() < end
        time.sleep(0.05)
    assert code == 7


@pytest.mark.skipif(sys.platform != "win32", reason="Windows")
def test_a_program_that_is_not_there_does_not_start(tmp_path):
    with pytest.raises(OSError):
        self_update.start_setup([str(tmp_path / "nothing.exe")], tmp_path)


# ---------- the next start ----------

def started(config, tmp_path, comfy, current=__version__):
    app = create_app(config, comfy=comfy, start_worker=False, config_path=tmp_path / "app.toml")
    with TestClient(app) as client:
        return client.get("/api/update").json()


def note(config, new: str):
    config.data_dir.mkdir(parents=True, exist_ok=True)
    (config.data_dir / self_update.MARKER).write_text(json.dumps({"from": "0.0.1", "to": new, "url": f"https://github.com/{REPO}/releases/tag/v{new}"}),
                                                      encoding="utf-8")


def test_the_next_start_says_an_update_did_not_finish(config, comfy, tmp_path):
    note(config, NEW)
    answer = started(config, tmp_path, comfy)
    assert answer["state"] == "failed" and answer["version"] == NEW and "didn't finish" in answer["error"] and __version__ in answer["error"]
    assert answer["url"].endswith(TAG)
    assert not (config.data_dir / self_update.MARKER).exists()
    assert started(config, tmp_path, comfy)["state"] == "idle"         # said once


def test_the_next_start_after_a_finished_update_says_nothing(config, comfy, tmp_path):
    note(config, __version__)
    assert started(config, tmp_path, comfy)["state"] == "idle"
    assert not (config.data_dir / self_update.MARKER).exists()
    assert "updated from 0.0.1" in (config.data_dir / "logs" / "planner.log").read_text(encoding="utf-8")


def test_an_unreadable_note_is_ignored(config, comfy, tmp_path):
    config.data_dir.mkdir(parents=True, exist_ok=True)
    (config.data_dir / self_update.MARKER).write_text("not json", encoding="utf-8")
    assert started(config, tmp_path, comfy)["state"] == "idle"


def test_old_downloads_are_removed_at_start_by_an_installed_copy_only(rig, tmp_path):
    old = rig.temp / f"{self_update.FOLDER_PREFIX}abc"
    other = rig.temp / "something-else"
    for folder in (old, other):
        folder.mkdir()
        (folder / "file").write_text("x")
    rig.updater.program_dir = tmp_path / "not-installed"
    rig.client.portal.call(rig.updater.start)
    assert old.exists()
    rig.updater.program_dir = tmp_path / "Programs" / "Comfy Planner"
    rig.client.portal.call(rig.updater.start)
    assert not old.exists() and other.exists()


# ---------- small parts ----------

def test_the_download_rule():
    allow = release_downloads(REPO, TAG)
    assert allow(f"{ADDRESS}/{NAME}", True) and allow(f"https://github.com/ekkusuu/Comfy-Planner/releases/download/{TAG}/{NAME}", True)
    assert not allow(f"{ADDRESS}/sub/{NAME}", True)
    assert not allow(f"{ADDRESS}/%2e%2e%2f{NAME}", True)
    assert not allow(f"https://user@github.com/{REPO}/releases/download/{TAG}/{NAME}", True)
    assert not allow(f"https://github.com:8443/{REPO}/releases/download/{TAG}/{NAME}", True)
    assert not allow(f"https://evil.example\\@github.com/{REPO}/releases/download/{TAG}/{NAME}", True)
    assert not allow(f"{FILES}/{NAME}", True)                       # the file servers are only reached through GitHub
    assert allow(f"{FILES}/{NAME}?sig=1", False) and allow(f"https://objects.githubusercontent.com/x/{NAME}", False)
    assert not allow(f"{ADDRESS}/{NAME}", False) and not allow("https://raw.githubusercontent.com/x", False)
    assert not allow("https://github.com:port/x", False)


def test_checksum_file():
    digest = "A" * 64
    assert checksum_for(f"{digest}  {NAME}\n", NAME) == "a" * 64
    assert checksum_for(f"{digest} *{NAME}\r\n", NAME) == "a" * 64
    assert checksum_for(digest, NAME) == "a" * 64
    for bad in ("", "not a hash", f"{digest}  other.exe", f"{digest[:-1]}  {NAME}"):
        with pytest.raises(UpdateError):
            checksum_for(bad, NAME)


@pytest.mark.parametrize("change", [{"tag_name": "v1.0.0"}, {"draft": True}, {"prerelease": True}])
def test_a_release_that_changed_is_refused(change):
    release = {"tag_name": TAG, "assets": FakeGitHub().assets, **change}
    with pytest.raises(UpdateError, match="changed on GitHub"):
        release_files(release, REPO, TAG, NEW)


@pytest.mark.parametrize("size", [0, -1, "10", None, self_update.MAX_SETUP_BYTES + 1])
def test_an_unlikely_size_is_refused(size):
    assets = [FakeGitHub.asset(NAME, size), FakeGitHub.asset(f"{NAME}.sha256", 100)]
    with pytest.raises(UpdateError, match="unlikely size"):
        release_files({"tag_name": TAG, "assets": assets}, REPO, TAG, NEW)


def test_agents_have_no_way_to_update_the_app():
    source = Path(mcp_server.__file__).read_text(encoding="utf-8")
    assert "/api/update" not in source and "self_update" not in source
