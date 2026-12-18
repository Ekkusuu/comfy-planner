"""Image tools: workflows that take one picture and need no text (kind "tool"; see comfy/slots.py).

Running one makes a single job with one image row and no planning. When it finishes, every picture ComfyUI saved is kept as an
image of that job (store_outputs), named after ComfyUI's file name, and the Gallery shows the job as one folder."""
import re
from pathlib import PurePosixPath

from app.comfy.slots import IMAGE_TOOL
from app.db import dumps, now
from app.fields import make_field
from app.queue.jobs import JobError, JobStore, why_not

UPLOAD_PREFIX = re.compile(r"^cp_[0-9a-f]{8}_")      # what POST /api/comfy/upload adds in front of a picture's name
COUNTER = re.compile(r"[_-]\d{3,}_?$")               # ComfyUI's "_00001_" after the name given to a Save Image node


def output_label(filename: str) -> str:
    """A layer's name from the file ComfyUI saved: "hair_front_00001_.png" is "hair_front". Without a name left, the file name."""
    stem = PurePosixPath(filename.replace("\\", "/")).stem
    return COUNTER.sub("", stem).strip("_- ") or stem


def source_name(name: str) -> str:
    """What to call the picture a tool ran on: the file name as the user gave it, without the upload's prefix and extension."""
    stem = PurePosixPath(name.replace("\\", "/")).stem
    return UPLOAD_PREFIX.sub("", stem) or stem


def tool_title(title: str) -> str:
    return " ".join(title.replace("_", " ").split())


def create_tool_job(store: JobStore, workflow_id: str, input_image: str, source: str, queue: bool = True,
                    source_image_id: int | None = None) -> dict:
    """One job that runs an image tool on `input_image` (a name ComfyUI has in its input folder). `source` names the picture in
    the Gallery folder's title: "<tool> – <source>"."""
    try:
        wf = store.library.get(workflow_id)
    except KeyError:
        raise JobError(f"Unknown workflow '{workflow_id}'.") from None
    if wf["kind"] != IMAGE_TOOL:
        raise JobError(f"'{wf['title']}' is not an image tool: it needs a request, so use Plan.", "workflow")
    if not wf["runnable"]:
        raise JobError(f"Workflow '{wf['title']}' is not runnable: {why_not(wf)}", "workflow")
    if store.cards is not None and not any(c["key"] == workflow_id for c in store.cards.usable("workflow")):
        raise JobError(f"'{wf['title']}' has no approved card. Approve it in the Library, or allow draft cards in Settings.", "workflow")
    fields = {"input_images": make_field([input_image], "locked", "the picture you chose")}
    recipe = {"workflow_id": wf["id"], "workflow_title": wf["title"], "index": 1, "seed": 0, "prompt": "", "input_images": [input_image]}
    meta = {"image_tool": True, **({"source_image_id": source_image_id} if source_image_id is not None else {})}
    job_id = store.db.execute(
        "INSERT INTO jobs (workflow_id, description, status, count, fields, issues, meta, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (workflow_id, f"{tool_title(wf['title'])} – {source}", "ready", 1, dumps(fields), "[]", dumps(meta), now())).lastrowid
    store._insert_images(job_id, [recipe])
    return store.queue_job(job_id) if queue else store.get_job(job_id)


def add_output(store: JobStore, job_id: int, recipe: dict, label: str) -> dict:
    """A further picture of the same run: a new image row after the job's last one, started now."""
    idx = store.db.row("SELECT MAX(idx) AS n FROM images WHERE job_id = ?", (job_id,))["n"] + 1
    image_id = store.db.execute(
        "INSERT INTO images (job_id, idx, status, seed, recipe, label, started_at, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (job_id, idx, "running", 0, dumps({**recipe, "index": idx}), label, now(), now())).lastrowid
    return store.get_image(image_id)

