"""The queue worker: one asyncio task that runs queued jobs, one image (one /prompt) at a time."""
import asyncio
import logging
import time
from datetime import date

from app.comfy.client import ComfyBusy, ComfyError, ComfyInterrupted, ComfyLost, ComfyUnreachable, backoff
from app.comfy.graph import GraphError, as_listed, build_graph, negative_text
from app.comfy.slots import IMAGE_TOOL
from app.config import Config
from app.events import EventBus
from app.library.workflows import WorkflowLibrary
from app.queue.jobs import JobStore
from app.queue.tools import add_output, output_label
from app.thumbs import BadImage, make_thumbs

log = logging.getLogger("worker")
POLL_SECONDS = 2.0
PREVIEW_SIGNAL_SECONDS = 0.4   # at most about 2 to 3 "new preview" signals a second per job
STOP_WAIT_SECONDS = 10.0       # how long a removal waits for the worker to let go of the image it interrupted


class QueueWorker:
    def __init__(self, store: JobStore, library: WorkflowLibrary, comfy, config: Config, events: EventBus):
        self.store, self.library, self.comfy, self.config, self.events = store, library, comfy, config, events
        self.paused_by_user = False
        self.held = False                        # held by the GPU lease (planning / card building)
        self.closing = False                     # an update is about to restart the app: no job starts (app/self_update.py)
        self.unreachable: str | None = None      # message while ComfyUI can't be reached
        self.current: dict | None = None         # {"job_id", "image_id", "prompt_id"}
        self._wake = asyncio.Event()
        self._idle = asyncio.Event()             # set while no image is being generated
        self._idle.set()
        self._released = asyncio.Event()         # set while the GPU lease isn't holding the queue
        self._released.set()
        self._run_task: asyncio.Task | None = None   # the comfy.run() call of the current image
        self._image_over: asyncio.Event | None = None    # set when the worker is done with the current image
        self._interrupts = 0                     # interrupts on their way to ComfyUI
        self._uninterrupted = asyncio.Event()    # set while there is none: an interrupt must not hit the next image
        self._uninterrupted.set()
        self._cancelled_jobs: set[int] = set()
        self._preview: tuple[int, int, bytes] | None = None   # (job_id, number, bytes): newest step preview of the image running now
        self._preview_signalled = 0.0
        self._task: asyncio.Task | None = None
        self._thumb_tasks: set[asyncio.Task] = set()   # thumbnails being cut in threads (kept so they aren't garbage collected)
        self.before_image = None                 # async callable run before each image: stops an LLM kept loaded (GpuLease.free_for_images)

    # ---------- lifecycle ----------

    def start(self):
        self.store.recover()
        self._task = asyncio.create_task(self.run_forever())

    async def stop(self):
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._preview = None

    def wake(self):
        self._wake.set()

    def pause(self):
        self.paused_by_user = True
        self._emit("queue")

    def resume(self):
        self.paused_by_user = False
        self.wake()
        self._emit("queue")

    async def hold(self):
        """Stop starting new images and wait for the current one to finish (the GPU lease needs the GPU)."""
        self.held = True
        self._released.clear()
        self._emit("queue")
        await self._idle.wait()

    def release(self):
        """End a hold. The queue continues unless the user paused it."""
        self.held = False
        self._released.set()
        self.wake()
        self._emit("queue")

    def has_work(self) -> bool:
        """True when images would start now if the GPU were free: a job is queued or running and the user hasn't paused the queue."""
        return not self.paused_by_user and self.store.has_runnable()

    def state(self) -> dict:
        return {"paused": self.paused_by_user, "held": self.held, "unreachable": self.unreachable, "current": self.current}

    def _emit(self, kind: str, **data):
        self.events.publish({"type": kind, **data, "queue": self.state()} if kind == "queue" else {"type": kind, **data})

    # ---------- main loop ----------

    async def run_forever(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("worker error")
                await asyncio.sleep(POLL_SECONDS)

    async def tick(self):
        """Run the next queued job, or wait for work."""
        job = None if self.paused_by_user or self.held or self.closing else self.store.next_queued()
        if job is None:
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), POLL_SECONDS)
            except asyncio.TimeoutError:
                pass
            return
        if not await self._comfy_ready():
            await asyncio.sleep(POLL_SECONDS)
            return
        if self.held:
            return   # the GPU lease took the queue while we were checking ComfyUI
        await self.run_job(job)

    async def _comfy_ready(self) -> bool:
        """Check ComfyUI is up; (un)set the 'not reachable' pause message."""
        up = await self.comfy.is_up()
        message = None if up else f"ComfyUI isn't reachable at {self.config.comfy_url}. Start it, and the queue continues."
        if message != self.unreachable:
            self.unreachable = message
            self._emit("queue")
        return up

    # ---------- one job ----------

    async def run_job(self, job: dict):
        self._cancelled_jobs.discard(job["id"])
        if not self.store.start_job(job["id"]):
            return   # cancelled or removed while we were checking ComfyUI
        self._emit("job", job_id=job["id"], status="running")
        wf = self.library.get(job["workflow_id"])
        api_graph = self.library.get_graph(job["workflow_id"])
        listed = await self._lora_names() if any(i["recipe"].get("loras") for i in job["images"]) else []
        for image in job["images"]:
            if not self.store.is_running(job["id"]):
                break   # cancelled while running
            if image["status"] != "pending":
                continue
            await self._gpu_ready()
            if not self.store.is_running(job["id"]):
                break   # cancelled while waiting for the GPU
            if not await self._run_image(job, image, wf, api_graph, listed):
                self.store.requeue_job(job["id"])   # ComfyUI went away or forgot the prompt: try again later
                self._emit("job", job_id=job["id"], status="queued")
                return
        final = self.store.finish_job(job["id"])
        self._emit("job", job_id=job["id"], status=final["status"])

    async def _gpu_ready(self):
        """Wait until the GPU lease isn't holding the queue (it may hold it between images), no LLM is left loaded on the GPU and no
        interrupt is on its way to ComfyUI. Nothing here may yield between the last check and the start of the image, so a lease taken meanwhile is noticed and waited for."""
        while True:
            await self._released.wait()
            if self.before_image:
                await self.before_image()
            await self._uninterrupted.wait()
            if self._released.is_set():
                return

    async def _lora_names(self) -> list[str]:
        """The LoRA files as ComfyUI lists them ([] when it can't say: running the image then reports why)."""
        try:
            info = await self._patient(self.comfy.object_info)
        except ComfyError:
            return []
        return info.get("LoraLoaderModelOnly", {}).get("input", {}).get("required", {}).get("lora_name", [[]])[0]

    async def _patient(self, call):
        """A call to ComfyUI, tried again while ComfyUI is too busy to answer. Nothing is paused, failed or requeued for that."""
        for delay in backoff():
            try:
                return await call()
            except ComfyBusy as e:
                log.info("%s Trying again in %.0f s.", e, delay)
                await asyncio.sleep(delay)

    async def _run_image(self, job: dict, image: dict, wf: dict, api_graph: dict, listed: list[str]) -> bool:
        """Generate one image. Returns False if ComfyUI is offline or lost the prompt (image goes back to pending)."""
        store, job_id = self.store, job["id"]
        recipe = image["recipe"]
        self._idle.clear()
        self._image_over = asyncio.Event()
        store.set_image(image["id"], "running")
        self.current = {"job_id": job_id, "image_id": image["id"], "idx": image["idx"], "prompt_id": None}
        self._emit("image", job_id=job_id, image_id=image["id"], idx=image["idx"], status="running")
        try:
            sent = {**recipe, "loras": as_listed(recipe.get("loras") or [], listed)}     # the stored recipe keeps our names
            graph = build_graph(api_graph, wf["slots"], sent, self.config.safety_negative)
            recipe = {**recipe, "negative_sent": negative_text(wf["slots"], recipe, self.config.safety_negative) if wf["slots"].get("negative") else None}
            self._run_task = asyncio.ensure_future(self._patient(lambda: self.comfy.run(
                graph, lambda e: self._on_event(job_id, image, e), lambda data: self._on_preview(job_id, data))))
            outputs = await self._run_task
            if not outputs:
                raise ComfyError("ComfyUI finished but returned no saved image.")
            tool = wf["kind"] == IMAGE_TOOL        # an image tool keeps every picture the run saved; any other workflow, the first
            kept = outputs if tool else outputs[:1]
            pictures = [await self.comfy.view(output) for output in kept]      # all of them first: a failure here leaves no half-kept run
            if not store.has_image(image["id"]):
                return True     # its Gallery folder was deleted while the picture was on its way (removal.stop_folder)
            for n, (output, data) in enumerate(zip(kept, pictures)):
                label = output_label(output.filename) if tool else None
                row = image if n == 0 else add_output(store, job_id, recipe, label)
                path = self._save(job_id, row["idx"], data)
                self._cut_thumbs(row["id"], path)
                store.set_image(row["id"], "done", file_path=path, recipe={**recipe, "index": row["idx"]} if n else recipe,
                                prompt_id=(self.current or {}).get("prompt_id"), **({"label": label} if tool else {}))
                self._emit("image", job_id=job_id, image_id=row["id"], idx=row["idx"], status="done", file=path)
        except ComfyUnreachable:
            if not store.is_running(job_id):         # cancelled meanwhile: nothing to try again
                self._image_cancelled(job_id, image)
                return True
            store.set_image(image["id"], "pending")
            self.unreachable = f"ComfyUI isn't reachable at {self.config.comfy_url}. Start it, and the queue continues."
            self._emit("queue")
            return False
        except ComfyLost as e:
            if not store.is_running(job_id):
                self._image_cancelled(job_id, image)   # a cancel took the prompt away
            else:
                log.warning("%s It will be made again.", e)
                store.set_image(image["id"], "pending")
                return False
        except ComfyInterrupted:
            self._image_cancelled(job_id, image)
        except asyncio.CancelledError:
            if job_id not in self._cancelled_jobs:
                raise   # the app is shutting down
            self._image_cancelled(job_id, image)
        except (ComfyError, GraphError) as e:
            if job_id in self._cancelled_jobs:      # the interrupt came back as an error
                self._image_cancelled(job_id, image)
                return True
            store.set_image(image["id"], "failed", error=str(e))
            self._emit("image", job_id=job_id, image_id=image["id"], idx=image["idx"], status="failed", error=str(e))
        finally:
            self.current = self._run_task = self._preview = None
            self._image_over.set()
            self._idle.set()
        return True

    def _image_cancelled(self, job_id: int, image: dict):
        self._cancelled_jobs.discard(job_id)
        self.store.set_image(image["id"], "cancelled", error="cancelled")
        self._emit("image", job_id=job_id, image_id=image["id"], idx=image["idx"], status="cancelled")

    def _on_event(self, job_id: int, image: dict, event: dict):
        if event["type"] == "queued" and self.current:
            self.current["prompt_id"] = event["prompt_id"]
        self._emit("progress", job_id=job_id, image_id=image["id"], idx=image["idx"], **event)

    def _on_preview(self, job_id: int, data: bytes):
        """Keep the newest step preview (memory only, one frame) and tell the UI, a few times a second at most."""
        if not self.current or self.current["job_id"] != job_id:
            return   # a late frame of an image that is over
        number = (self._preview[1] + 1) if self._preview and self._preview[0] == job_id else 1
        self._preview = (job_id, number, data)
        now = time.monotonic()
        if now - self._preview_signalled >= PREVIEW_SIGNAL_SECONDS:
            self._preview_signalled = now
            self._emit("preview", job_id=job_id, number=number)

    def preview_for(self, job_id: int) -> bytes | None:
        """The newest step preview of this job's running image, or None."""
        return self._preview[2] if self._preview and self._preview[0] == job_id else None

    def _save(self, job_id: int, idx: int, data: bytes) -> str:
        """Write the PNG to data/images/YYYY-MM-DD/<job>-<n>.png; returns the path relative to data/images."""
        rel = f"{date.today().isoformat()}/{job_id}-{idx}.png"
        target = self.config.images_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return rel

    def _cut_thumbs(self, image_id: int, rel: str):
        """Make the thumbnails the Gallery and the Queue ask for first in a thread, without holding up the next image.
        A page that asks before they are done just makes them itself (thumbs.ensure_thumb); older images still get theirs that way."""
        def cut():
            try:
                make_thumbs(self.config, image_id, self.config.images_dir / rel)
            except (BadImage, OSError):
                log.warning("could not cut thumbnails for image %s", image_id, exc_info=True)
        task = asyncio.ensure_future(asyncio.to_thread(cut))
        self._thumb_tasks.add(task)
        task.add_done_callback(self._thumb_tasks.discard)

    async def finish_thumbs(self):
        """Wait for the thumbnails being cut now. Before a delete: a picture being read can't be moved, and a thumbnail written
        late would outlive its image."""
        if self._thumb_tasks:
            await asyncio.wait(set(self._thumb_tasks))

    # ---------- cancel ----------

    async def cancel_job(self, job_id: int) -> dict:
        """Cancel a job; if it's the running one also interrupt ComfyUI and drop its pending prompt."""
        job = self.store.cancel_job(job_id)
        await self.interrupt_job(job_id)
        self._emit("job", job_id=job_id, status="cancelled")
        return job

    async def interrupt_job(self, job_id: int, wait: bool = False):
        """Stop the image of this job in ComfyUI, if it is the one being made; the job's state is the caller's to set (first,
        so no further image of it starts). `wait`: return only once the worker is done with that image, or after STOP_WAIT_SECONDS."""
        current, run_task, over = self.current, self._run_task, self._image_over
        if not current or current["job_id"] != job_id:
            return
        self._cancelled_jobs.add(job_id)
        self._interrupts += 1
        self._uninterrupted.clear()      # the next image waits: a ComfyUI that can't aim its interrupt stops whatever it is making
        try:
            if run_task and not run_task.done():
                # none: nothing was sent yet (ComfyUI is busy), and an interrupt without a name would stop someone else's job
                prompt_id = current.get("prompt_id") or self.comfy.active_prompt
                if prompt_id:
                    await self.comfy.delete_queued([prompt_id])
                    if not run_task.done():
                        await self.comfy.interrupt(prompt_id)
        except ComfyError:
            log.warning("could not interrupt ComfyUI", exc_info=True)
        finally:
            if run_task:
                run_task.cancel()   # don't wait for a prompt we just removed from ComfyUI's queue
            self._interrupts -= 1
            if not self._interrupts:
                self._uninterrupted.set()
        if wait:
            try:
                await asyncio.wait_for(over.wait(), STOP_WAIT_SECONDS)
            except asyncio.TimeoutError:
                log.warning("job %s: the interrupted image has not ended after %.0f s", job_id, STOP_WAIT_SECONDS)
