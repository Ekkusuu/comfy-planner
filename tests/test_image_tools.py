"""Image tools: a workflow with one input picture and no prompt is a tool; running it keeps every picture ComfyUI saved, in
order and named after its file; the Gallery shows them as one folder that downloads as a ZIP."""
import io
import json
import zipfile

import pytest

from app.comfy.client import OutputImage
from app.library.card_models import WorkflowCard
from app.queue import tools
from tests.conftest import PNG, TAGWF, import_fixture
from tests.test_planning_flow import app  # noqa: F401  (the planning app fixture)

LAYERS = ["layers/hair_back_00001_.png", "layers/hair_front_00001_.png", "layers/face_00001_.png"]


def tool_file(tmp_path) -> str:
    """An API-format workflow: one LoadImage, one image node, a SaveImage. No sampler, so no prompt."""
    graph = {"1": {"class_type": "LoadImage", "inputs": {"image": "example.png"}, "_meta": {"title": "Picture"}},
             "2": {"class_type": "ImageScaleBy", "inputs": {"image": ["1", 0], "upscale_method": "lanczos", "scale_by": 1.0}},
             "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0], "filename_prefix": "layers/out"}}}
    path = tmp_path / "Split into layers.json"
    path.write_text(json.dumps(graph), encoding="utf-8")
    return str(path)


def outputs_of(*names, seen=None):
    async def run(graph, on_event=None, on_preview=None):
        if seen is not None:
            seen.append(graph)
        return [OutputImage(n.split("/")[-1], n.split("/")[0] if "/" in n else "") for n in names]
    return run


async def test_a_picture_in_and_no_prompt_makes_an_image_tool(library, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    assert wf["kind"] == "tool" and wf["runnable"] == 1 and wf["warnings"] == []
    assert wf["slots"]["positive"] is None and len(wf["slots"]["input_images"]) == 1
    assert (await import_fixture(library, TAGWF))["kind"] == "t2i"


async def test_every_output_of_a_tool_run_is_kept_in_order_with_its_label(library, store, worker, comfy, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    sent = []
    comfy.run = outputs_of(*LAYERS, seen=sent)
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo")
    assert job["status"] == "queued" and job["description"] == "Split into layers – photo" and len(job["images"]) == 1
    await worker.tick()
    done = store.get_job(job["id"])
    assert done["status"] == "done", done["error"]
    assert sent[0]["1"]["inputs"]["image"] == "cp_ab12cd34_photo.png"          # the picture goes into the LoadImage node
    assert [(i["idx"], i["label"], i["status"]) for i in done["images"]] == [(1, "hair_back", "done"), (2, "hair_front", "done"), (3, "face", "done")]
    assert all((store.config.images_dir / i["file_path"]).read_bytes() == PNG for i in done["images"])    # the bytes, alpha and all


async def test_a_job_that_is_not_a_tool_keeps_one_picture_whatever_comfy_returns(library, store, worker, comfy):
    wf = await import_fixture(library, TAGWF)
    comfy.run = outputs_of("a_00001_.png", "b_00001_.png")
    job = store.create_job(wf["id"], 1, {"prompts": ["a cat"]}, queue=True)
    await worker.tick()
    done = store.get_job(job["id"])
    assert done["status"] == "done" and [(i["idx"], i["label"]) for i in done["images"]] == [(1, None)]


def test_a_tool_run_is_a_gallery_folder_that_downloads_as_a_zip_and_planning_refuses_tools(app, tmp_path):
    client, st = app.client, app.client.app.state
    wf = client.post("/api/workflows/import", json={"path": tool_file(tmp_path)}).json()
    assert client.get("/api/image-tools").json() == []                                  # no approved card yet
    card = WorkflowCard(kind="tool", purpose="Splits a picture into layers.", best_for="cutting out parts")
    st.cards.save_built("workflow", wf["id"], card)
    assert client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "input_image": "x.png"}).status_code == 400
    st.cards.approve("workflow", wf["id"])
    assert [t["id"] for t in client.get("/api/image-tools").json()] == [wf["id"]]
    assert client.post("/api/plan", json={"request": "a cat", "workflow_id": wf["id"]}).status_code == 400
    assert client.post("/api/image-tools/run", json={"workflow_id": app.ids["tagwf"], "input_image": "x.png"}).status_code == 400   # not a tool

    job = client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "input_image": "cp_ab12cd34_my photo.png"}).json()
    assert job["status"] == "queued" and job["description"] == "Split into layers – my photo"
    store = st.store
    first = job["images"][0]
    for n, label in enumerate(["hair_back", "hair_front", "face"]):
        row = first if n == 0 else tools.add_output(store, job["id"], first["recipe"], label)
        path = f"2026-11-01/{job['id']}-{row['idx']}.png"
        (store.config.images_dir / path).parent.mkdir(parents=True, exist_ok=True)
        (store.config.images_dir / path).write_bytes(PNG)
        store.set_image(row["id"], "done", file_path=path, label=label)

    entries = client.get("/api/gallery").json()["entries"]
    assert [(e["type"], e["key"], e["count"], e["tool"], e["title"]) for e in entries] == [("group", f"j{job['id']}", 3, True, "Split into layers – my photo")]
    zipped = client.get(f"/api/gallery/groups/j{job['id']}/zip")
    assert zipped.status_code == 200 and zipped.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive:
        assert archive.namelist() == ["01_hair_back.png", "02_hair_front.png", "03_face.png"] and archive.read("02_hair_front.png") == PNG
