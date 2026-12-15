""""Update now": install a newer release from inside the app. Nothing here runs unless the user presses that button.

  1. download   the release's ComfyPlanner-Setup-<version>.exe from GitHub into a new temp folder, and check it against the
                release's .sha256 file. A file that doesn't match is deleted.
  2. wait       never cut work off: while something generates or plans, the user chooses to wait for it or to cancel.
  3. hand over  start Setup outside this process's tree. Setup asks Comfy Planner to quit, installs over this copy and
                starts it again (installer/comfy-planner.iss, the /UPDATE=1 switch).

Only a copy that Setup installed can do this (why_not). Just before Setup starts, data/update.json notes the version it is
for; the next start reads it, so an update that didn't finish is said. The steps are logged to data/logs/planner.log and
Setup writes its own log to data/logs/update-setup.log. MCP agents have no tool for any of it."""
import asyncio
import contextlib
import ctypes
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx

from app.config import ROOT, Config
from app.events import EventBus
from app.setup.catalog import Asset
from app.setup.downloader import ChecksumError, DownloadError, Downloader, sha256_file
from app.updates import UpdateChecker, is_newer
from app.version import __version__

log = logging.getLogger("app.update")

FOLDER_PREFIX = "comfy-planner-update-"     # the temp folder of one download
MARKER = "update.json"                      # in the data folder: the update Setup was started for
SETUP_LOG = "update-setup.log"              # in data/logs
# Silent but with its progress window; no questions; Restart Manager closes what still holds a file after Setup has asked
# the app and the MCP bridge to quit.
SETUP_FLAGS = ("/SP-", "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL", "/FORCECLOSEAPPLICATIONS", "/UPDATE=1")
FILE_HOSTS = {"objects.githubusercontent.com", "release-assets.githubusercontent.com"}      # where GitHub sends a release's files from
MAX_SETUP_BYTES = 500 << 20
CHECK_SECONDS = 2.0         # how often a waiting update looks again, and how often Setup is looked at
QUIET_CHECKS = 3            # after waiting, nothing may happen this many looks in a row (one job or plan can lead to the next)
HANDOVER_SECONDS = 300      # Setup closes the app long before this; an app that is still here by then was not updated
ACTIVE = ("downloading", "waiting", "installing")


class UpdateError(Exception):
    """The update can't go on; the message is plain words with the next step, for the person using the app."""


def why_not(folder: Path) -> str:
    """"" when `folder` holds a copy that Setup installed and so can update; else why it can't, in plain words."""
    if sys.platform != "win32":
        return "Updating from inside the app works on Windows only."
    if (folder / ".git").exists():
        return "This copy runs from a source checkout, so it can't update itself."
    if not ((folder / "Comfy Planner.exe").is_file() and any(folder.glob("unins*.exe"))):
        return "This copy wasn't installed with Setup, so it can't update itself."
    return ""


def busy_reason(st) -> str:
    """What an update would cut off right now ("" when nothing), from the app's state. Jobs that only wait, in a paused queue
    or for a ComfyUI that is off, are not cut off: they are still there after the restart."""
    if st.worker.current or st.db.row("SELECT 1 AS x FROM jobs WHERE status = 'running' LIMIT 1"):
        return "A job is generating."
    if st.planner.busy:
        return "A plan is running."
    if st.builder.busy:
        return "A card is being built."
    if st.setup.running:
        return "Setup is downloading files."
    if st.worker.has_work() and not st.worker.unreachable:
        return "Jobs are waiting in the queue."
    return ""


# ---------- what may be downloaded ----------

def release_downloads(repo: str, tag: str) -> Callable[[str, bool], bool]:
    """The download rule of an update, over https only. It starts at this repository's download address for this tag on
    github.com, and may be sent on to GitHub's file servers and nowhere else."""
    start = f"/{repo}/releases/download/{tag}/".lower()

    def allow(url: str, first: bool) -> bool:
        try:
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
                return False
        except ValueError:      # not an address at all
            return False
        if not first:
            return parts.hostname in FILE_HOSTS
        path = unquote(parts.path).lower()
        return parts.hostname == "github.com" and path.startswith(start) and "/" not in path[len(start):]
    return allow


def release_files(release: dict, repo: str, tag: str, version: str) -> tuple[dict, dict]:
    """The setup and its checksum file, out of GitHub's answer about the release `tag`."""
    if release.get("tag_name") != tag or release.get("draft") or release.get("prerelease"):
        raise UpdateError(f"Version {version} changed on GitHub. Check for updates again.")
    assets = {a.get("name"): a for a in release.get("assets") or [] if isinstance(a, dict)}
    name = f"ComfyPlanner-Setup-{version}.exe"
    allow = release_downloads(repo, tag)
    for wanted in (name, f"{name}.sha256"):
        if wanted not in assets:
            raise UpdateError(f"Version {version} has no {wanted} to download yet. Retry later, or open the release page.")
        if not allow(str(assets[wanted].get("browser_download_url")), True):
            raise UpdateError("The release points to a download outside its GitHub page, so nothing was downloaded. Open the release page to check it.")
    size = assets[name].get("size")
    if not isinstance(size, int) or not 0 < size <= MAX_SETUP_BYTES:
        raise UpdateError(f"GitHub gives an unlikely size for {name}, so nothing was downloaded. Open the release page to check it.")
    return assets[name], assets[f"{name}.sha256"]


def checksum_for(text: str, name: str) -> str:
    """The SHA-256 a .sha256 file gives for `name`: lines of "<hash>  <name>"."""
    for line in text.splitlines():
        parts = line.split()
        if parts and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]) and (len(parts) == 1 or parts[-1].lstrip("*") == name):
            return parts[0].lower()
    raise UpdateError("The release's checksum file can't be read, so the setup was not downloaded. Open the release page to check it.")


# ---------- starting Setup ----------

# A helper Python starts the program and leaves at once. Quitting Comfy Planner ends the server's whole process tree
# (launcher/Launcher.cs, taskkill /T), and this way Setup is not in it.
_STARTER = """
import subprocess, sys

def start(more):
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | more
    return subprocess.Popen(sys.argv[1:], creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

try:
    program = start(subprocess.CREATE_BREAKAWAY_FROM_JOB)      # also out of a job (an agent that started the app) whose end would end it
except PermissionError:
    program = start(0)
print(program.pid)
"""


class Process:
    """A running program that is not our child, followed by its process id (Windows)."""

    def __init__(self, pid: int):
        self.pid = pid
        self._kernel = ctypes.WinDLL("kernel32")
        self._kernel.OpenProcess.restype = wintypes.HANDLE
        self._kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        self._handle = self._kernel.OpenProcess(0x00100000 | 0x1000, False, pid)        # wait for it, and read its exit code

    def poll(self) -> int | None:
        """None while it runs, else its exit code (-1 when it was gone before it could be followed)."""
        if not self._handle:
            return -1
        if self._kernel.WaitForSingleObject(self._handle, 0) != 0:
            return None
        code = wintypes.DWORD()
        self._kernel.GetExitCodeProcess(self._handle, ctypes.byref(code))
        return code.value


def start_setup(args: list[str], folder: Path) -> Process:
    """Start `args` (Setup and its switches) on its own, in `folder`. Raises OSError when it can't be started."""
    own = ("__PYVENV_LAUNCHER__", "PYTHONUNBUFFERED", "VIRTUAL_ENV")      # the server's own: the app Setup starts again must not get them
    env = {k: v for k, v in os.environ.items() if k.upper() not in own}
    try:
        done = subprocess.run([sys.executable, "-I", "-c", _STARTER, *args], cwd=folder, env=env, capture_output=True, text=True,
                              timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as e:
        raise OSError("it did not start in time") from e
    if done.returncode or not done.stdout.strip().isdigit():
        raise OSError((done.stderr.strip().splitlines() or ["it did not start"])[-1])
    return Process(int(done.stdout))


# ---------- the update ----------

class Updater:
    """One update at a time. `busy` says what is going on in the app (busy_reason); `hold(True)` keeps the queue from starting
    anything while Setup takes over. The state, as GET /api/update and the `update` events give it:

      idle         nothing going on
      busy         work is going on and the user has to choose: wait for it (install with when_idle) or cancel
      downloading  the setup is on its way (received of total bytes)
      waiting      downloaded and checked; waiting for the work in `busy` to end
      installing   Setup is running and about to close the app
      failed       `error` says what went wrong and what to do; nothing of the attempt is left
    """

    def __init__(self, checker: UpdateChecker, config: Config, events: EventBus, busy: Callable[[], str], hold: Callable[[bool], None],
                 transport: httpx.AsyncBaseTransport | None = None, program_dir: Path = ROOT, temp_dir: Path | None = None,
                 launch: Callable[[list[str], Path], Process] = start_setup, current: str = __version__):
        self.checker, self.config, self.events, self.busy, self.hold = checker, config, events, busy, hold
        self.transport, self.program_dir, self.launch, self.current = transport, program_dir, launch, current
        self.temp_dir = temp_dir or Path(tempfile.gettempdir())
        self.state, self.version, self.url, self.error, self.waiting_for = "idle", "", "", "", ""
        self.received = self.total = 0
        self.when_idle = False
        self._folder: Path | None = None                 # the temp folder of this attempt
        self._setup: tuple[Path, str] | None = None      # the downloaded, checked setup and its SHA-256
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._said = 0.0                                 # when progress was last published

    def status(self) -> dict:
        reason = why_not(self.program_dir)
        return {"can_update": not reason, "why_not": reason, "state": self.state, "version": self.version, "url": self.url,
                "received": self.received, "total": self.total, "busy": self.waiting_for, "error": self.error}

    # ---------- at start and at shutdown ----------

    def start(self):
        """At app start: say how the last update went, and remove what earlier downloads left in the temp folder."""
        marker = self.config.data_dir / MARKER
        try:
            noted = json.loads(marker.read_text(encoding="utf-8"))
            old, new, url = str(noted["from"]), str(noted["to"]), str(noted["url"])
        except FileNotFoundError:
            noted = None
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("could not read %s", marker, exc_info=True)
            noted = None
        with contextlib.suppress(OSError):      # never keep the app from starting
            marker.unlink(missing_ok=True)
        if noted and not is_newer(new, self.current):
            log.info("updated from %s to %s", old, self.current)
            asyncio.get_running_loop().call_later(120, self._clean_temp)      # Setup may still be closing: look again later
        elif noted:
            self.version, self.url, self.state = new, url, "failed"
            self.error = (f"The update to version {new} didn't finish, so this is still version {self.current}. Retry, or run the setup "
                          f"from the release page. Setup's log is data\\logs\\{SETUP_LOG}.")
            log.warning("the update to %s didn't finish; this is still %s", new, self.current)
        self._clean_temp()

    async def close(self):
        await self._stop()
        if self.state != "installing":      # Setup runs from the temp folder
            self._discard()

    def _clean_temp(self):
        if why_not(self.program_dir):
            return      # only an installed copy ever downloads one
        for folder in self.temp_dir.glob(f"{FOLDER_PREFIX}*"):
            if folder != self._folder:
                shutil.rmtree(folder, ignore_errors=True)      # a running Setup keeps its file; the next start gets it

    # ---------- what the user asks for ----------

    async def install(self, version: str, when_idle: bool = False) -> dict:
        """Update to `version`, the one the update check offers. With work going on and no `when_idle`, the state becomes
        "busy" and nothing is cut off. Raises UpdateError for a copy that can't update itself."""
        async with self._lock:
            if reason := why_not(self.program_dir):
                raise UpdateError(reason)
            if self.state == "installing":
                return self.status()
            if self.state in ("downloading", "waiting") and version == self.version:
                self.when_idle = self.when_idle or when_idle
                return self.status()
            await self._stop()
            if version != self.version:
                self._discard()
                self.url = ""
            self.version, self.when_idle, self.error, self.waiting_for = version, when_idle, "", ""
            found = await self.checker.check(self.config.update_repo, self.current, fresh=True)   # Update now: never a stale answer
            if "error" in found:
                self._fail(found["error"])
            elif not found["newer"]:
                self._fail(f"Version {version} is not on offer any more. Check for updates again.")
            elif found["latest"] != version:       # a newer one came out meanwhile: Retry installs that one
                self.version, self.url = found["latest"], found["url"]
                self._fail(f"Version {self.version} has been released since. Retry to install it instead of {version}.")
            elif not when_idle and self._setup is None and (reason := self.busy()):
                self.url = found["url"]
                self._set("busy", waiting_for=reason)
            else:
                self.url = found["url"]
                log.info("update to %s asked for%s", version, " (when the queue is idle)" if when_idle else "")
                self._set("downloading" if self._setup is None else "waiting")
                self._task = asyncio.create_task(self._run(found["tag"]))
            return self.status()

    async def cancel(self) -> dict:
        """Drop the update that is downloading or waiting, or put away a failure. Not once Setup is running."""
        async with self._lock:
            if self.state == "installing":
                raise UpdateError("Setup is already running, so the update can't be cancelled now.")
            await self._stop()
            if self.state in ACTIVE or self.state == "busy":
                log.info("update to %s cancelled", self.version)
            self._discard()
            self.version, self.url, self.error = "", "", ""
            self._set("idle")
            return self.status()

    # ---------- the steps ----------

    async def _run(self, tag: str):
        try:
            if self._setup is None:
                await self._download(tag)
            if not self.when_idle and (reason := self.busy()):      # work began during the download
                self._set("busy", waiting_for=reason)               # the checked file is kept for the user's answer
                return
            await self._wait_for_idle()
            await self._hand_over()
        except UpdateError as e:
            self._fail(str(e))
        except ChecksumError:
            self._fail("The download didn't match the release's checksum, so it was deleted. Retry, and if it happens again, get the "
                       "setup from the release page.")
        except DownloadError as e:
            lost = isinstance(e.__cause__, httpx.HTTPError)
            self._fail("The download from GitHub was interrupted. Check your internet connection, then retry." if lost
                       else f"{e} You can also get the setup from the release page.")
        except OSError as e:
            self._fail(f"The update couldn't be saved on this computer ({e.strerror or e}). Free some disk space, then retry.")
        except Exception:
            log.exception("the update crashed")
            self._fail("The update failed unexpectedly. Retry, or get the setup from the release page.")

    async def _download(self, tag: str):
        repo = self.config.update_repo.strip()
        release, error = await self.checker.release(repo, tag)
        if error:
            raise UpdateError(error)
        setup, checksum = release_files(release, repo, tag, self.version)
        self._folder = Path(tempfile.mkdtemp(prefix=FOLDER_PREFIX, dir=self.temp_dir))
        server = Downloader(self._folder, self.transport, release_downloads(repo, tag))
        sha256 = checksum_for((await server.read(checksum["browser_download_url"], 4096)).decode("utf-8", "replace"), setup["name"])
        log.info("downloading %s (%d bytes) to %s", setup["name"], setup["size"], self._folder)
        path = await server.fetch(Asset(setup["name"], setup["browser_download_url"], setup["size"], sha256), self._progress, asyncio.Event())
        log.info("%s matches its checksum (sha256 %s)", setup["name"], sha256)
        self._setup = (path, sha256)

    async def _wait_for_idle(self):
        quiet, needed = 0, 1        # nothing going on right now: go ahead at once
        while quiet < needed:
            if reason := self.busy():
                if self.state != "waiting" or reason != self.waiting_for:
                    log.info("waiting before installing: %s", reason)
                    self._set("waiting", waiting_for=reason)
                quiet, needed = 0, QUIET_CHECKS
            else:
                quiet += 1
            if quiet < needed:
                await asyncio.sleep(CHECK_SECONDS)

    async def _hand_over(self):
        """Start Setup and let it close the app. Returning at all (an error) means the app was not updated."""
        self.hold(True)     # no await between the last look at busy() and this: nothing new starts from here on
        self._set("installing")
        path, sha256 = self._setup
        if await asyncio.to_thread(sha256_file, path) != sha256:
            raise UpdateError("The downloaded setup changed after it was checked, so it was deleted. Retry to download it again.")
        logs = self.config.data_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        (self.config.data_dir / MARKER).write_text(json.dumps({"from": self.current, "to": self.version, "url": self.url}), encoding="utf-8")
        args = [str(path), *SETUP_FLAGS, f"/SERVERPID={os.getpid()}", f"/DIR={self.program_dir}", f"/LOG={logs / SETUP_LOG}"]
        log.info("starting Setup: %s", subprocess.list2cmdline(args))
        try:
            setup = await asyncio.to_thread(self.launch, args, path.parent)
        except OSError as e:
            raise UpdateError(f"Setup couldn't be started ({e}). Nothing was changed. Retry, or get the setup from the release page.") from e
        log.info("Setup is running (pid %s); it closes the app, installs version %s and starts it again", setup.pid, self.version)
        deadline = time.monotonic() + HANDOVER_SECONDS
        while time.monotonic() < deadline:
            if (code := setup.poll()) is not None:
                raise UpdateError(f"Setup stopped before it installed anything (exit code {code}). Retry, or run the setup from the release "
                                  f"page. Setup's log is data\\logs\\{SETUP_LOG}.")
            await asyncio.sleep(CHECK_SECONDS)
        raise UpdateError("Setup didn't close Comfy Planner. Quit it from the tray icon, then run the setup from the release page.")

    # ---------- state ----------

    def _progress(self, received: int, total: int):
        self.received, self.total = received, total
        if received >= total or time.monotonic() - self._said > 0.25:
            self._said = time.monotonic()
            self._publish()

    def _set(self, state: str, waiting_for: str = ""):
        self.state, self.waiting_for = state, waiting_for
        self._publish()

    def _publish(self):
        self.events.publish({"type": "update", "update": self.status()})

    def _fail(self, message: str):
        log.warning("update to %s failed: %s", self.version, message)
        self.hold(False)
        self._discard()
        (self.config.data_dir / MARKER).unlink(missing_ok=True)
        self.error = message
        self._set("failed")

    async def _stop(self):
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._task = None

    def _discard(self):
        """Delete this attempt's download."""
        if self._folder:
            shutil.rmtree(self._folder, ignore_errors=True)
        self._folder = self._setup = None
        self.received = self.total = 0
