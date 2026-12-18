"""Image tools: a workflow with one input picture and no prompt is a tool; running it keeps every picture ComfyUI saved, in
order and named after its file; the Gallery shows them as one folder that downloads as a ZIP."""
import asyncio
import io
import json
import re
import sqlite3
import zipfile
from pathlib import Path

import pytest
from PIL import Image as PILImage

from app.comfy.client import ComfyError, ComfyUnreachable, OutputImage
from app.comfy.graph import GraphError, build_graph
from app.comfy.slots import detect_slots
from app.db import Database, dumps
from app.library.card_builder import merge_workflow, prefill_workflow
from app.library.card_models import WorkflowCard
from app.library.cards import CardStore
from app.queue import archive, tools
from app.queue.groups import Groups
from app.queue.jobs import JobError, JobStore
from tests.conftest import FIXTURES, PNG, QWEN, TAGWF, import_fixture
from tests.test_planning_flow import app  # noqa: F401  (the planning app fixture)

LAYERS = ["layers/hair_back_00001_.png", "layers/hair_front_00001_.png", "layers/face_00001_.png"]
TOOL_CARD = WorkflowCard(kind="tool", purpose="Splits a picture into layers.", best_for="cutting out parts")


def tool_graph() -> dict:
    """An API-format workflow: one LoadImage, one image node, a SaveImage. No sampler, so no prompt."""
    return {"1": {"class_type": "LoadImage", "inputs": {"image": "example.png"}, "_meta": {"title": "Picture"}},
            "2": {"class_type": "ImageScaleBy", "inputs": {"image": ["1", 0], "upscale_method": "lanczos", "scale_by": 1.0}},
            "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0], "filename_prefix": "layers/out"}}}


def tool_file(tmp_path) -> str:
    """An API-format workflow: one LoadImage, one image node, a SaveImage. No sampler, so no prompt."""
    path = tmp_path / "Split into layers.json"
    path.write_text(json.dumps(tool_graph()), encoding="utf-8")
    return str(path)


def missing_tool_file(tmp_path) -> str:
    """A tool-shaped workflow that needs an upscaler model ComfyUI doesn't have, so it cannot run yet."""
    graph = {"1": {"class_type": "LoadImage", "inputs": {"image": "example.png"}},
             "2": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": "missing_upscaler.pth"}},
             "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["2", 0], "image": ["1", 0]}},
             "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": "up"}}}
    path = tmp_path / "Missing tool.json"
    path.write_text(json.dumps(graph), encoding="utf-8")
    return str(path)


def outputs_of(*names, seen=None):
    async def run(graph, on_event=None, on_preview=None):
        if seen is not None:
            seen.append(graph)
        return [OutputImage(n.split("/")[-1], n.split("/")[0] if "/" in n else "") for n in names]
    return run


def alpha_png(seed: int = 0) -> bytes:
    """A small RGBA PNG with clear and half-transparent pixels."""
    img = PILImage.new("RGBA", (4, 4), (0, 0, 0, 0))
    img.putpixel((0, 0), (255, 0, 0, 128))
    img.putpixel((1, 1), (0, 255, 0, 255))
    img.putpixel((2, 2), (0, 0, 255, seed % 256))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def add_tool(app, tmp_path, *, approve=True, missing=False):
    client, st = app.client, app.client.app.state
    wf = client.post("/api/workflows/import", json={"path": missing_tool_file(tmp_path) if missing else tool_file(tmp_path)}).json()
    st.cards.save_built("workflow", wf["id"], TOOL_CARD)
    if approve:
        st.cards.approve("workflow", wf["id"])
    return wf


def make_gallery_image(st, workflow_id, prompt="a cat on a mat", label=None, rel=None):
    job = st.store.create_job(workflow_id, 1, {"prompts": [prompt]})
    image = job["images"][0]
    rel = rel or f"2026-11-01/{job['id']}-1.png"
    path = st.config.images_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(PNG)
    st.store.set_image(image["id"], "done", file_path=rel, label=label)
    return st.store.get_image(image["id"])


def seed_tool_outputs(app, workflow_id, labels):
    """A tool job whose finished pictures are rows 1..N with the labels, each with PNG on disk."""
    client, st = app.client, app.client.app.state
    job = client.post("/api/image-tools/run", json={"workflow_id": workflow_id, "input_image": "cp_ab12cd34_photo.png"}).json()
    store, first = st.store, job["images"][0]
    for n, label in enumerate(labels):
        row = first if n == 0 else tools.add_output(store, job["id"], first["recipe"], label)
        path = f"2026-11-01/{job['id']}-{row['idx']}.png"
        (store.config.images_dir / path).parent.mkdir(parents=True, exist_ok=True)
        (store.config.images_dir / path).write_bytes(PNG)
        store.set_image(row["id"], "done", file_path=path, label=label)
    return job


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


# ---------- slots, graph and cards ----------

def test_slots_see_a_single_load_image_and_no_sampler_as_a_tool():
    slots = detect_slots(tool_graph())
    assert slots["kind"] == "tool" and slots["problems"] == []
    assert slots["positive"] is None and slots["negative"] is None and slots["model"] is None
    assert slots["input_images"] == [{"node": "1", "input": "image", "label": "Picture"}]
    assert slots["outputs"] == [{"node": "3", "input": "images"}]


def test_slots_do_not_make_a_tool_out_of_two_pictures_or_a_sampler():
    two = tool_graph()
    two["4"] = {"class_type": "LoadImage", "inputs": {"image": "other.png"}}
    slots = detect_slots(two)
    assert slots["kind"] == "edit" and "no KSampler found" in slots["problems"] and slots["positive"] is None

    edit = {"1": {"class_type": "LoadImage", "inputs": {"image": "example.png"}},
            "2": {"class_type": "KSampler", "inputs": {}},
            "3": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}}}
    assert detect_slots(edit)["kind"] == "edit"

    txt2img = {"1": {"class_type": "KSampler", "inputs": {}}, "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}}}
    assert detect_slots(txt2img)["kind"] == "t2i"


async def test_build_graph_skips_the_prompt_for_a_tool_and_uses_the_recipe_picture(library, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    original = library.get_graph(wf["id"])
    sent = build_graph(original, wf["slots"], {"prompt": "this must not be needed", "input_images": ["cp_12345678_pic.png"]}, [])
    assert sent["1"]["inputs"]["image"] == "cp_12345678_pic.png" and original["1"]["inputs"]["image"] == "example.png"
    with pytest.raises(GraphError, match="needs an input image"):
        build_graph(original, wf["slots"], {"prompt": "", "input_images": []}, [])


async def test_a_tool_card_keeps_only_purpose_and_best_for(library, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    base = prefill_workflow(wf, library.get_graph(wf["id"]))
    assert base.kind == "tool" and base.input_images == ["Picture"] and base.settings.steps.rec is None
    failed = merge_workflow(base, None, wf)
    assert failed.needs_attention == ["purpose", "best_for"] and failed.examples == []
    fill = {"purpose": "Splits a picture into layers.", "best_for": "cutting out parts", "family": "Anima",
            "prompt_style": {"kind": "tags", "quality_prefix": "masterpiece", "rules": ["tags only"]},
            "settings": {"cfg": {"rec": 5, "min": 4, "max": 6}, "steps": {"rec": 30, "min": 20, "max": 40},
                         "samplers": ["euler"], "schedulers": ["simple"], "sizes": [], "pixel_budget": {}, "hires": None},
            "warnings": ["keep CFG under 6"], "examples": ["1girl, solo"], "use_full_notes": True}
    card = merge_workflow(base, fill, wf)
    assert card.purpose == fill["purpose"] and card.best_for == fill["best_for"]
    assert card.prompt_style.quality_prefix == "" and card.prompt_style.rules == []
    assert card.warnings == [] and card.examples == [] and card.use_full_notes is False


def test_manual_override_marks_an_edit_workflow_as_a_tool_via_the_slots_route(app):
    client, st = app.client, app.client.app.state
    wf = client.post("/api/workflows/import", json={"path": str(FIXTURES / f"{QWEN}.json")}).json()
    assert wf["kind"] == "edit" and len(wf["slots"]["input_images"]) == 1
    marked = {**wf["slots"], "kind": "tool"}
    res = client.put(f"/api/workflows/{wf['id']}/slots", json=marked)
    assert res.status_code == 200 and res.json()["kind"] == "tool" and res.json()["slots"]["kind"] == "tool"
    assert client.get(f"/api/workflows/{wf['id']}").json()["kind"] == "tool"
    # A tool needs its one picture: without an input image slot the override falls back to a text-to-image workflow.
    res = client.put(f"/api/workflows/{wf['id']}/slots", json={**marked, "input_images": []})
    assert res.status_code == 200 and res.json()["kind"] == "t2i"


# ---------- names and tool jobs (no queue) ----------

@pytest.mark.parametrize("filename, label", [
    ("layers/hair_front_00001_.png", "hair_front"),
    ("layers\\hair_back_00002_.png", "hair_back"),
    ("hair_front_00001_.png", "hair_front"),
    ("plain_name.png", "plain_name"),
    ("plain-name_12.png", "plain-name_12"),
    ("plain-00001.png", "plain"),
    ("digits_12345_00001_.png", "digits_12345"),
    ("12345_00001_.png", "12345"),
    ("12345.png", "12345"),
    ("00001_.png", "00001"),
    ("_00001_.png", "_00001_"),
    ("folder/sub/layer_00001_.png", "layer"),
])
def test_output_label_names_a_tool_output_up_to_its_counter(filename, label):
    assert tools.output_label(filename) == label


@pytest.mark.parametrize("name, source", [
    ("cp_ab12cd34_photo.png", "photo"),
    ("cp_ab12cd34_my photo.png", "my photo"),
    ("photo.png", "photo"),
    ("layers/cp_00000000_x.jpg", "x"),
    ("C:\\Pictures\\cp_ab12cd34_holiday.png", "holiday"),
    ("cp_AB12CD34_photo.png", "cp_AB12CD34_photo"),
    ("cp_ab12cd34_photo", "photo"),
])
def test_source_name_strips_the_upload_prefix_and_extension(name, source):
    assert tools.source_name(name) == source


def test_tool_title_normalizes_underscores_and_spaces():
    assert tools.tool_title("Split_into   layers") == "Split into layers"
    assert tools.tool_title(" remove background ") == "remove background"


async def test_create_tool_job_refuses_workflows_it_cannot_run(db, config, library, tmp_path):
    cards = CardStore(db, config)
    store = JobStore(db, config, library, cards=cards)
    wf = await library.import_path(tool_file(tmp_path))
    tag = await import_fixture(library, TAGWF)
    missing = await library.import_path(missing_tool_file(tmp_path))
    for workflow_id, message in (("nope", "Unknown workflow"), (tag["id"], "not an image tool"),
                                 (missing["id"], "not runnable"), (wf["id"], "no approved card")):
        with pytest.raises(JobError, match=message):
            tools.create_tool_job(store, workflow_id, "cp_12345678_x.png", "x")
    cards.save_built("workflow", wf["id"], TOOL_CARD)
    with pytest.raises(JobError, match="no approved card"):
        tools.create_tool_job(store, wf["id"], "cp_12345678_x.png", "x")
    config.allow_draft_cards = True
    assert tools.create_tool_job(store, wf["id"], "cp_12345678_x.png", "x", queue=False)["status"] == "ready"
    cards.approve("workflow", wf["id"])
    config.allow_draft_cards = False
    assert tools.create_tool_job(store, wf["id"], "cp_12345678_x.png", "x", queue=False)["status"] == "ready"


async def test_create_tool_job_records_the_picture_and_tool_meta(library, store, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "my photo", queue=False, source_image_id=42)
    assert (job["status"], job["count"], job["description"]) == ("ready", 1, "Split into layers – my photo")
    assert job["fields"]["input_images"]["value"] == ["cp_ab12cd34_photo.png"] and job["fields"]["input_images"]["source"] == "locked"
    assert job["meta"] == {"image_tool": True, "source_image_id": 42}
    assert [(i["idx"], i["status"], i["label"], i["seed"]) for i in job["images"]] == [(1, "pending", None, 0)]
    recipe = job["images"][0]["recipe"]
    assert recipe["input_images"] == ["cp_ab12cd34_photo.png"] and recipe["prompt"] == "" and recipe["workflow_id"] == wf["id"]
    queued = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_other.png", "other", queue=True)
    assert queued["status"] == "queued" and queued["meta"] == {"image_tool": True}


async def test_add_output_appends_an_image_row_with_the_next_index_and_label(library, store, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo", queue=False)
    first = job["images"][0]
    second = tools.add_output(store, job["id"], first["recipe"], "hair_front")
    third = tools.add_output(store, job["id"], first["recipe"], "face")
    assert [(i["idx"], i["status"], i["label"]) for i in store.get_job(job["id"])["images"]] == [
        (1, "pending", None), (2, "running", "hair_front"), (3, "running", "face")]
    assert [second["idx"], third["idx"]] == [2, 3]
    assert second["recipe"]["index"] == 2 and third["recipe"]["index"] == 3 and bool(second["tool"]) and bool(third["tool"])


# ---------- running tool jobs ----------

async def test_a_tool_run_with_one_output_is_a_single_gallery_image(library, store, worker, comfy, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    comfy.run = outputs_of("layers/only_00001_.png")
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo")
    await worker.tick()
    await worker.finish_thumbs()
    done = store.get_job(job["id"])
    assert done["status"] == "done" and [(i["idx"], i["label"]) for i in done["images"]] == [(1, "only")]
    groups = Groups(store)
    entries = groups.gallery()["entries"]
    assert len(entries) == 1 and entries[0]["type"] == "image" and entries[0]["label"] == "only" and bool(entries[0]["tool"]) is True
    folder = groups.get(f"j{job['id']}")
    assert folder["count"] == 1 and folder["tool"] is True and folder["title"] == "Split into layers – photo"


async def test_a_tool_run_with_many_outputs_keeps_them_all_in_order(library, store, worker, comfy, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    names = [f"layers/layer_{i:02d}_00001_.png" for i in range(1, 26)]
    comfy.run = outputs_of(*names)
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo")
    await worker.tick()
    await worker.finish_thumbs()
    done = store.get_job(job["id"])
    assert done["status"] == "done" and len(done["images"]) == 25
    assert [(i["idx"], i["label"], i["status"]) for i in done["images"]] == [(i, f"layer_{i:02d}", "done") for i in range(1, 26)]
    assert all((store.config.images_dir / i["file_path"]).read_bytes() == PNG for i in done["images"])
    groups = Groups(store)
    entries = groups.gallery()["entries"]
    assert [(e["type"], e["key"], e["count"], e["tool"]) for e in entries] == [("group", f"j{job['id']}", 25, True)]
    file = archive.zip_images(store.config, groups.get(f"j{job['id']}")["images"])
    try:
        with zipfile.ZipFile(file) as zipped:
            assert zipped.namelist() == [f"{i:02d}_layer_{i:02d}.png" for i in range(1, 26)]
    finally:
        file.close()


async def test_a_tool_run_keeps_transparent_png_bytes_through_save_and_zip(library, store, worker, comfy, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    pictures = {"a_00001_.png": alpha_png(10), "b_00001_.png": alpha_png(200)}
    comfy.run = outputs_of("layers/a_00001_.png", "layers/b_00001_.png")

    async def view(output):
        return pictures[output.filename]
    comfy.view = view
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo")
    await worker.tick()
    await worker.finish_thumbs()
    done = store.get_job(job["id"])
    assert done["status"] == "done" and [(i["label"], i["status"]) for i in done["images"]] == [("a", "done"), ("b", "done")]
    for image in done["images"]:
        saved = (store.config.images_dir / image["file_path"]).read_bytes()
        expected = pictures[f"{image['label']}_00001_.png"]
        assert saved == expected                                                     # no re-encoding on the way to disk
        with PILImage.open(io.BytesIO(saved)) as img:
            assert img.mode == "RGBA" and img.getpixel((0, 0)) == (255, 0, 0, 128) and img.getpixel((1, 1)) == (0, 255, 0, 255)
    file = archive.zip_images(store.config, Groups(store).get(f"j{job['id']}")["images"])
    try:
        with zipfile.ZipFile(file) as zipped:
            assert zipped.namelist() == ["01_a.png", "02_b.png"]
            for name, info in zip(zipped.namelist(), done["images"]):
                raw = zipped.read(name)
                assert raw == (store.config.images_dir / info["file_path"]).read_bytes()
                with PILImage.open(io.BytesIO(raw)) as img:
                    assert img.mode == "RGBA" and img.getpixel((0, 0))[3] == 128 and img.getpixel((1, 1))[3] == 255
    finally:
        file.close()


async def test_a_job_that_is_not_a_tool_keeps_one_picture_whatever_comfy_returns(library, store, worker, comfy):
    wf = await import_fixture(library, TAGWF)
    comfy.run = outputs_of("a_00001_.png", "b_00001_.png")
    job = store.create_job(wf["id"], 1, {"prompts": ["a cat"]}, queue=True)
    await worker.tick()
    done = store.get_job(job["id"])
    assert done["status"] == "done" and [(i["idx"], i["label"]) for i in done["images"]] == [(1, None)]
    assert len(list(store.config.images_dir.rglob("*.png"))) == 1


async def test_if_fetching_any_tool_output_fails_no_picture_is_kept(library, store, worker, comfy, config, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    comfy.run = outputs_of(*LAYERS)
    calls = []

    async def view(output):
        calls.append(output.filename)
        if len(calls) == 2:
            raise ComfyError("/view failed for hair_front_00001_.png: 500")
        return PNG
    comfy.view = view
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo")
    await worker.tick()
    done = store.get_job(job["id"])
    assert done["status"] == "failed" and "/view failed" in done["error"]
    assert [(i["idx"], i["status"], i["label"], i["file_path"]) for i in done["images"]] == [(1, "failed", None, None)]
    assert list(config.images_dir.rglob("*.png")) == []


async def test_a_tool_run_waits_again_when_comfy_is_unreachable_while_fetching(library, store, worker, comfy, config, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    comfy.run = outputs_of(*LAYERS)
    calls = []

    async def view(output):
        calls.append(output.filename)
        if len(calls) == 2:
            raise ComfyUnreachable("ComfyUI went away")
        return PNG
    comfy.view = view
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo")
    await worker.tick()
    done = store.get_job(job["id"])
    assert done["status"] == "queued" and worker.unreachable
    assert [(i["idx"], i["status"], i["label"], i["file_path"]) for i in done["images"]] == [(1, "pending", None, None)]
    assert list(config.images_dir.rglob("*.png")) == []


async def test_a_tool_run_whose_folder_was_deleted_keeps_nothing(library, store, worker, comfy, config, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    comfy.run = outputs_of(*LAYERS)
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_view(output):
        started.set()
        await release.wait()
        return PNG
    comfy.view = slow_view
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo")
    task = asyncio.create_task(worker.tick())
    await asyncio.wait_for(started.wait(), 5)
    store.cancel_job(job["id"])                      # what removing the Gallery folder does to its running job ...
    store.db.execute("DELETE FROM images WHERE job_id = ?", (job["id"],))      # ... and its image rows
    release.set()
    await asyncio.wait_for(task, 5)
    after = store.get_job(job["id"])
    assert after["status"] == "cancelled" and after["images"] == []
    assert list(config.images_dir.rglob("*.png")) == []


# ---------- retry, cancel, remove ----------

async def test_retrying_a_tool_job_with_mode_all_replaces_its_extra_outputs(library, store, worker, comfy, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    comfy.run = outputs_of(*LAYERS)
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo")
    await worker.tick()
    assert len(store.get_job(job["id"])["images"]) == 3
    comfy.run = outputs_of("layers/only_00001_.png", "layers/second_00001_.png")
    retried = store.retry_job(job["id"], "all")
    assert retried["status"] == "queued" and [(i["idx"], i["status"]) for i in retried["images"]] == [(1, "pending")]
    await worker.tick()
    await worker.finish_thumbs()
    done = store.get_job(job["id"])
    assert done["status"] == "done"
    assert [(i["idx"], i["label"], i["status"]) for i in done["images"]] == [(1, "only", "done"), (2, "second", "done")]


async def test_retrying_a_failed_tool_run_with_mode_failed_runs_it_again(library, store, worker, comfy, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    comfy.run = outputs_of("layers/a_00001_.png", "layers/b_00001_.png")
    fail = {"on": True}

    async def view(output):
        if fail["on"]:
            raise ComfyError("/view failed")
        return PNG
    comfy.view = view
    job = tools.create_tool_job(store, wf["id"], "cp_ab12cd34_photo.png", "photo")
    await worker.tick()
    assert store.get_job(job["id"])["status"] == "failed"
    fail["on"] = False
    assert store.retry_job(job["id"], "failed")["status"] == "queued"
    await worker.tick()
    await worker.finish_thumbs()
    done = store.get_job(job["id"])
    assert done["status"] == "done" and [(i["idx"], i["label"]) for i in done["images"]] == [(1, "a"), (2, "b")]


async def test_cancel_and_remove_a_tool_job_like_any_other_job(library, store, worker, comfy, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    comfy.run = outputs_of("layers/only_00001_.png")
    removed = tools.create_tool_job(store, wf["id"], "cp_12345678_a.png", "a")
    assert store.remove_job(removed["id"]) == "deleted"
    with pytest.raises(KeyError):
        store.get_job(removed["id"])
    cancelled = tools.create_tool_job(store, wf["id"], "cp_12345678_b.png", "b")
    out = await worker.cancel_job(cancelled["id"])
    assert out["status"] == "cancelled" and {i["status"] for i in out["images"]} == {"cancelled"}
    assert store.retry_job(cancelled["id"], "failed")["status"] == "queued"
    await worker.tick()
    await worker.finish_thumbs()
    done = store.get_job(cancelled["id"])
    assert done["status"] == "done" and done["images"][0]["status"] == "done"
    assert store.remove_job(cancelled["id"]) == "hidden" and store.get_job(cancelled["id"])["cleared_at"] is not None
    assert store.get_job(cancelled["id"])["images"][0]["status"] == "done"       # the Gallery picture stays


async def test_cancelling_a_running_tool_job_interrupts_comfy_and_keeps_no_extra_rows(library, store, worker, comfy, tmp_path):
    wf = await library.import_path(tool_file(tmp_path))
    comfy.gate = asyncio.Event()
    comfy.started.clear()
    job = tools.create_tool_job(store, wf["id"], "cp_12345678_a.png", "a")
    ticking = asyncio.create_task(worker.tick())
    await asyncio.wait_for(comfy.started.wait(), 5)
    await worker.cancel_job(job["id"])
    await asyncio.wait_for(ticking, 5)
    final = store.get_job(job["id"])
    assert final["status"] == "cancelled" and comfy.interrupted and comfy.deleted == [["p1"]]
    assert len(final["images"]) == 1 and final["images"][0]["status"] == "cancelled"


# ---------- ZIP archive ----------

def test_archive_entry_names_are_numbered_and_sanitized():
    assert archive.entry_name(1, 2, {"label": "hair_front", "idx": 1}) == "01_hair_front.png"
    assert archive.entry_name(1, 2, {"label": None, "idx": 7}) == "01_image_7.png"
    assert archive.entry_name(1, 3, {"label": "hair_back", "idx": 1}) == "001_hair_back.png"
    assert archive.entry_name(2, 2, {"label": "..", "idx": 4}) == "02_image_4.png"
    assert archive.entry_name(2, 2, {"label": "  hair .. ", "idx": 4}) == "02_hair.png"
    assert archive.entry_name(3, 2, {"label": 'a/b:c*?"<>|\\d', "idx": 3}) == "03_a_b_c_d.png"


def test_archive_keeps_duplicate_labels_apart_by_position_and_skips_gone_files(config):
    folder = "2026-11-01"
    (config.images_dir / folder).mkdir(parents=True, exist_ok=True)
    for n in (1, 3):
        (config.images_dir / folder / f"{n}.png").write_bytes(PNG)
    images = [{"idx": 1, "label": "layer", "file_path": f"{folder}/1.png"},
              {"idx": 2, "label": "layer", "file_path": f"{folder}/2.png"},      # file is gone: left out
              {"idx": 3, "label": "layer", "file_path": f"{folder}/3.png"}]
    file = archive.zip_images(config, images)
    try:
        with zipfile.ZipFile(file) as zipped:
            assert zipped.namelist() == ["01_layer.png", "02_layer.png"]
            assert zipped.read("01_layer.png") == PNG and zipped.read("02_layer.png") == PNG
    finally:
        file.close()


def test_zip_pads_positions_to_three_digits_for_a_hundred_pictures(config):
    folder = "2026-11-01"
    (config.images_dir / folder).mkdir(parents=True, exist_ok=True)
    images = []
    for i in range(1, 101):
        (config.images_dir / folder / f"{i}.png").write_bytes(PNG)
        images.append({"idx": i, "label": None, "file_path": f"{folder}/{i}.png"})
    file = archive.zip_images(config, images)
    try:
        with zipfile.ZipFile(file) as zipped:
            names = zipped.namelist()
            assert len(names) == 100 and names[0] == "001_image_1.png" and names[-1] == "100_image_100.png"
    finally:
        file.close()


def test_download_disposition_sanitizes_the_folder_title():
    header = archive.disposition('split / "layers":\n\x00 – photo')
    assert header.startswith('attachment; filename="') and "\n" not in header and "\x00" not in header
    assert 'filename="split _ _layers_ _ photo.zip"' in header
    assert "filename*=UTF-8''split%20_%20_layers_%20%E2%80%93%20photo.zip" in header
    assert 'filename="images.zip"' in archive.disposition("..")


# ---------- API routes ----------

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
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive_file:
        assert archive_file.namelist() == ["01_hair_back.png", "02_hair_front.png", "03_face.png"] and archive_file.read("02_hair_front.png") == PNG


def test_list_image_tools_only_offers_runnable_tools_with_a_usable_card(app, tmp_path):
    client, st = app.client, app.client.app.state
    wf = add_tool(app, tmp_path, approve=False)
    missing = add_tool(app, tmp_path, missing=True)
    assert client.get("/api/image-tools").json() == []                                      # draft cards are not usable by default
    try:
        st.config.allow_draft_cards = True
        assert [t["id"] for t in client.get("/api/image-tools").json()] == [wf["id"]]
    finally:
        st.config.allow_draft_cards = False
    st.cards.approve("workflow", wf["id"])
    st.cards.save_built("workflow", missing["id"], TOOL_CARD)
    st.cards.approve("workflow", missing["id"])
    assert client.get("/api/image-tools").json() == [{"id": wf["id"], "title": "Split into layers",
                                                       "purpose": "Splits a picture into layers.", "best_for": "cutting out parts",
                                                       "cover_image_id": None}]


def test_run_tool_on_an_uploaded_picture_queues_or_prepares_a_job(app, tmp_path):
    client = app.client
    wf = add_tool(app, tmp_path)
    queued = client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "input_image": "cp_ab12cd34_my photo.png"}).json()
    assert queued["status"] == "queued" and queued["description"] == "Split into layers – my photo"
    assert queued["meta"] == {"image_tool": True} and queued["images"][0]["recipe"]["input_images"] == ["cp_ab12cd34_my photo.png"]
    assert client.get("/api/queue").json()["jobs"][0]["id"] == queued["id"]
    ready = client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "input_image": "x.png", "queue": False}).json()
    assert ready["status"] == "ready" and [i["status"] for i in ready["images"]] == ["pending"]
    assert [j["id"] for j in client.get("/api/queue").json()["jobs"]] == [queued["id"]]


def test_run_tool_rejects_missing_both_and_unknown_ids(app, tmp_path):
    client = app.client
    wf = add_tool(app, tmp_path)
    missing = add_tool(app, tmp_path, missing=True)
    def status(body):
        return client.post("/api/image-tools/run", json=body)
    res = status({"workflow_id": wf["id"]})
    assert res.status_code == 400 and "exactly one" in res.json()["detail"]
    res = status({"workflow_id": wf["id"], "image_id": 1, "input_image": "x.png"})
    assert res.status_code == 400 and "exactly one" in res.json()["detail"]
    res = status({"workflow_id": "nope", "input_image": "x.png"})
    assert res.status_code == 400 and "Unknown workflow" in res.json()["detail"]
    res = status({"workflow_id": wf["id"], "image_id": 9999})
    assert res.status_code == 404 and "Not found" in res.json()["detail"]
    res = status({"workflow_id": missing["id"], "input_image": "x.png"})
    assert res.status_code == 400 and "not runnable" in res.json()["detail"]
    res = status({"workflow_id": app.ids["tagwf"], "input_image": "x.png"})
    assert res.status_code == 400 and "not an image tool" in res.json()["detail"]


@pytest.mark.xfail(strict=True, reason="POST /api/image-tools/run accepts input_image='' and queues a job with an empty picture name (app/tool_routes.py:48,50 check only for None)")
def test_run_tool_refuses_an_empty_input_image(app, tmp_path):
    client = app.client
    wf = add_tool(app, tmp_path)
    res = client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "input_image": ""})
    assert res.status_code == 400


def test_run_tool_rejects_a_gallery_picture_without_a_finished_file(app, tmp_path):
    client, st = app.client, app.client.app.state
    wf = add_tool(app, tmp_path)
    job = client.post("/api/jobs", json={"workflow_id": app.ids["tagwf"], "fields": {"prompts": ["a cat"]}}).json()
    image_id = job["images"][0]["id"]
    assert client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "image_id": image_id}).status_code == 400  # still pending
    st.store.set_image(image_id, "done", file_path="2026-11-01/gone.png")
    res = client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "image_id": image_id})
    assert res.status_code == 400 and "no file" in res.json()["detail"]
    st.store.set_image(image_id, "failed", error="boom", file_path=None)
    assert client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "image_id": image_id}).status_code == 400


def test_run_tool_on_a_gallery_picture_uploads_it_and_names_the_job_after_it(app, tmp_path):
    client, st = app.client, app.client.app.state
    wf = add_tool(app, tmp_path)
    image = make_gallery_image(st, app.ids["tagwf"], rel="2026-11-01/shot one.png", label="hair_front")
    uploads = []

    async def upload(name, data):
        uploads.append((name, data))
        return "stored_" + name
    st.comfy.upload_image = upload
    res = client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "image_id": image["id"]})
    assert res.status_code == 200
    job = res.json()
    assert job["status"] == "queued" and job["description"] == "Split into layers – hair_front"
    assert job["meta"] == {"image_tool": True, "source_image_id": image["id"]}
    assert len(uploads) == 1 and uploads[0][1] == PNG
    assert re.match(r"^cp_[0-9a-f]{8}_shot_one\.png$", uploads[0][0])
    assert job["images"][0]["recipe"]["input_images"] == ["stored_" + uploads[0][0]]


def test_run_tool_names_a_job_after_the_prompt_or_image_number(app, tmp_path):
    client, st = app.client, app.client.app.state
    wf = add_tool(app, tmp_path)

    async def upload(name, data):
        return name
    st.comfy.upload_image = upload
    long_prompt = "a bright yellow bicycle leaning on a red brick wall"
    assert len(long_prompt) > 40
    first = make_gallery_image(st, app.ids["tagwf"], prompt=long_prompt)
    job = client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "image_id": first["id"]}).json()
    assert job["description"] == f"Split into layers – {long_prompt[:39].rstrip()}…"

    second = make_gallery_image(st, app.ids["tagwf"], prompt="temp")
    st.store.db.execute("UPDATE images SET recipe = ? WHERE id = ?", (dumps({"prompt": ""}), second["id"]))
    job = client.post("/api/image-tools/run", json={"workflow_id": wf["id"], "image_id": second["id"]}).json()
    assert job["description"] == f"Split into layers – image {second['id']}"


def test_planning_and_manual_job_creation_refuse_an_image_tool(app, tmp_path):
    client = app.client
    wf = add_tool(app, tmp_path)
    res = client.post("/api/plan", json={"request": "a cat", "workflow_id": wf["id"]})
    assert res.status_code == 400 and "image tool" in res.json()["detail"] and client.get("/api/plans").json() == []
    res = client.post("/api/jobs", json={"workflow_id": wf["id"], "fields": {"prompts": ["a cat"]}})
    assert res.status_code == 400 and "image tool" in res.json()["detail"] and client.get("/api/jobs").json() == []


@pytest.mark.xfail(strict=True, reason="PATCH /api/jobs/{id} can switch a ready job to an image tool workflow; update_fields has no kind check (app/queue/jobs.py:397-404), so it stores a prompt job on a tool that fails at run")
def test_changing_a_job_to_a_tool_workflow_is_refused(app, tmp_path):
    client = app.client
    wf = add_tool(app, tmp_path)
    job = client.post("/api/jobs", json={"workflow_id": app.ids["tagwf"], "fields": {"prompts": ["a cat"]}}).json()
    res = client.patch(f"/api/jobs/{job['id']}", json={"workflow_id": wf["id"]})
    assert res.status_code == 400 and "image tool" in res.json()["detail"]


def test_the_zip_route_works_for_any_folder_and_refuses_unknown_or_empty_ones(app):
    client, st = app.client, app.client.app.state
    job = client.post("/api/jobs", json={"workflow_id": app.ids["tagwf"], "count": 3, "description": "three by hand",
                                         "fields": {"prompts": ["a", "b", "c"]}}).json()
    store = st.store
    for image in job["images"]:
        path = f"2026-11-01/{job['id']}-{image['idx']}.png"
        (store.config.images_dir / path).parent.mkdir(parents=True, exist_ok=True)
        (store.config.images_dir / path).write_bytes(PNG)
        store.set_image(image["id"], "done", file_path=path)
    entries = client.get("/api/gallery").json()["entries"]
    assert [(e["type"], e["key"], e["count"], e["tool"], e["title"]) for e in entries] == [("group", f"j{job['id']}", 3, False, "three by hand")]
    zipped = client.get(f"/api/gallery/groups/j{job['id']}/zip")
    assert zipped.status_code == 200
    assert 'filename="three by hand.zip"' in zipped.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive_file:
        assert archive_file.namelist() == ["01_image_1.png", "02_image_2.png", "03_image_3.png"]
        assert all(archive_file.read(name) == PNG for name in archive_file.namelist())
    empty = client.post("/api/jobs", json={"workflow_id": app.ids["tagwf"], "fields": {"prompts": ["a"]}}).json()
    for key in ("j9999", "nope", f"j{empty['id']}"):
        assert client.get(f"/api/gallery/groups/{key}/zip").status_code == 404


def test_a_tool_folder_zip_sanitizes_odd_labels_and_keeps_duplicates_separate(app, tmp_path):
    client = app.client
    wf = add_tool(app, tmp_path)
    job = seed_tool_outputs(app, wf["id"], ["hair", "hair", 'a/b:c*?"<>|\\d', ".."])
    zipped = client.get(f"/api/gallery/groups/j{job['id']}/zip")
    assert zipped.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive_file:
        names = archive_file.namelist()
        assert names[:2] == ["01_hair.png", "02_hair.png"]
        assert names[2].startswith("03_a_b_c") and names[2].endswith("d.png")
        assert all(not any(ch in name for ch in '/\\:*?"<>|') for name in names)
        assert names[3] == "04_image_4.png"
        assert all(archive_file.read(name) == PNG for name in names)
    assert "filename*=UTF-8''" in zipped.headers["content-disposition"]


def test_an_old_database_without_an_image_label_column_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, workflow_id TEXT, description TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,
            count INTEGER NOT NULL, fields TEXT NOT NULL, position REAL NOT NULL DEFAULT 0, error TEXT, created_at TEXT NOT NULL, started_at TEXT,
            finished_at TEXT, plan_id INTEGER, issues TEXT NOT NULL DEFAULT '[]', meta TEXT NOT NULL DEFAULT '{}', cleared_at TEXT);
        CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL, idx INTEGER NOT NULL, status TEXT NOT NULL, seed INTEGER NOT NULL,
            prompt_id TEXT, file_path TEXT, recipe TEXT NOT NULL, error TEXT, rating INTEGER, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
            UNIQUE (job_id, idx));
    """)
    old.execute("INSERT INTO jobs (id, description, status, count, fields, created_at) VALUES (1, 'old', 'done', 1, ?, 'x')",
                (dumps({"prompts": {"value": ["old prompt"], "source": "auto", "reason": ""}}),))
    old.execute("INSERT INTO images (id, job_id, idx, status, seed, file_path, recipe, created_at, finished_at) VALUES (1, 1, 1, 'done', 1, 'd/1.png', ?, 'x', 'x')",
                (dumps({"prompt": "old prompt"}),))
    old.commit()
    old.close()
    db = Database(path)
    try:
        columns = {r["name"] for r in db.conn.execute("PRAGMA table_info(images)")}
        assert "label" in columns
        row = db.row("SELECT * FROM images WHERE id = 1")
        assert row["label"] is None and row["file_path"] == "d/1.png"
        db.execute("UPDATE images SET label = 'hair_front' WHERE id = 1")
        assert db.row("SELECT label FROM images WHERE id = 1")["label"] == "hair_front"
    finally:
        db.close()
    Database(path).close()            # opening the upgraded database again changes nothing
    fresh = Database(":memory:")
    try:
        assert "label" in {r["name"] for r in fresh.conn.execute("PRAGMA table_info(images)")}
    finally:
        fresh.close()
