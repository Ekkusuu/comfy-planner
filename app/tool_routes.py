"""API routes for image tools: list the ones you can run, run one on a Gallery picture or an uploaded one, and download a
Gallery folder as a ZIP."""
import asyncio
import re
import uuid
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.comfy.slots import IMAGE_TOOL
from app.queue import archive
from app.queue.groups import clip
from app.queue.jobs import JobError
from app.queue.tools import create_tool_job, source_name

CHUNK = 1024 * 1024


class RunTool(BaseModel):
    workflow_id: str
    image_id: int | None = None         # a finished picture of the Gallery ...
    input_image: str | None = None      # ... or a name from POST /api/comfy/upload (exactly one of them)
    queue: bool = True


def register_tool_routes(app):
    def S(request: Request):
        return request.app.state

    def tools(st) -> list[dict]:
        """The image tools that can be run now: runnable, with a usable card."""
        cards = {c["key"]: c["card"] for c in st.cards.usable("workflow")}
        return [{"id": wf["id"], "title": wf["title"], "purpose": cards[wf["id"]].get("purpose", ""), "best_for": cards[wf["id"]].get("best_for", ""),
                 "cover_image_id": wf["cover_image_id"]}
                for wf in st.library.list() if wf["kind"] == IMAGE_TOOL and wf["runnable"] and wf["id"] in cards]

    @app.get("/api/image-tools")
    async def list_image_tools(request: Request):
        return tools(S(request))

    @app.post("/api/image-tools/run")
    async def run_image_tool(request: Request, body: RunTool):
        """Run an image tool on one picture: the Gallery picture `image_id` (sent on to ComfyUI), or `input_image`, a name from
        /api/comfy/upload. One job is queued; no planning, no request text. Returns the job."""
        st = S(request)
        if (body.image_id is None) == (body.input_image is None):
            raise JobError("Give exactly one of image_id and input_image.", "input_images")
        if body.input_image is not None and not body.input_image.strip():
            raise JobError("input_image is empty: give the name /api/comfy/upload returned.", "input_images")
        if body.input_image is not None:
            name, source, source_id = body.input_image, source_name(body.input_image), None
        else:
            image = st.store.get_image(body.image_id)
            path = st.config.images_dir / image["file_path"] if image["file_path"] else None
            if image["status"] != "done" or not path or not path.is_file():
                raise JobError("That picture has no file to run the tool on.", "input_images")
            data = await asyncio.to_thread(path.read_bytes)
            source = image.get("label") or clip(image["recipe"].get("prompt", ""), 40) or f"image {image['id']}"
            source_id = image["id"]
            safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(image["file_path"]).name)
            name = await st.comfy.upload_image(f"cp_{uuid.uuid4().hex[:8]}_{safe}", data)
        job = create_tool_job(st.store, body.workflow_id, name, source, body.queue, source_id)
        st.worker.wake()
        return job

    @app.get("/api/gallery/groups/{key}/zip")
    async def gallery_group_zip(request: Request, key: str):
        """The folder's finished pictures as one ZIP, in order (01_hair_back.png, 02_...)."""
        st = S(request)
        group = st.groups.get(key)
        if not group["images"]:
            raise HTTPException(404, "This folder has no pictures.")
        file = await asyncio.to_thread(archive.zip_images, st.config, group["images"])

        def chunks():
            with file:
                while block := file.read(CHUNK):
                    yield block
        return StreamingResponse(chunks(), media_type="application/zip", headers={"Content-Disposition": archive.disposition(group["title"])})
