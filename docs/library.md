# Library

The **Library** holds what the planner may use: **Workflows**, **LoRAs** and **Wildcards**.

## Workflows

A workflow is an image recipe you built in ComfyUI.

- **Import** lists the workflows saved in ComfyUI (**Saved in ComfyUI**). Importing needs ComfyUI running.
- The app keeps its own converted copy and never changes your file.
- On import it checks for missing model files and nodes, and finds the **slots**: the node inputs that hold the prompt, seed, size and other values. You can correct the slots.
- **Ready** means everything the workflow needs is there. After adding a missing file, press **Rescan**.
- Importing a workflow again picks up your changes in ComfyUI. A slot map you confirmed is kept.

If a workflow cannot be converted, export it in ComfyUI in API format (**Export (API)**) and import that file.

## Image tools

An **image tool** is a workflow that takes one picture and needs no request text: it removes a background, enlarges a picture, splits it into transparent layers and so on. The app recognises one by its shape: exactly one **Load Image** node and no sampler, so no prompt. The Library marks it **Image tool**. The app includes no image tools: you import your own, and the custom nodes and models it needs are installed in ComfyUI. A workflow that does not fit this can be marked as a tool by sending its slot map back with `"kind": "tool"` to `PUT /api/workflows/{id}/slots`.

- A tool needs an approved card like any workflow (or a draft, when **Planner may use draft cards** is on). Its card holds only **Purpose** and **Best for**; there is nothing to write prompts for.
- A tool is never offered on **Plan**, and planning refuses it.
- In the **Gallery**, open a picture, choose **More actions**, **Run an image tool**, then the tool. The entry appears once there is a tool that can run and has a usable card. The picture is sent to ComfyUI and the job is queued.
- Every picture the run saves is kept, in ComfyUI's order and named after its file, for example `hair_front` from `hair_front_00001_.png`. Transparency is kept. The pictures appear together as one Gallery folder named like `Split into layers – <picture>`, with a checkerboard behind them, and **Download ZIP** saves them in order (`01_hair_back.png`, `02_hair_front.png`). Any Gallery folder can be downloaded this way.
- The job is queued like any other: it can be stopped, retried and removed, and it waits for the graphics card under the same rules.

## Cards

A card is a short description of a workflow or a LoRA. The planner reads cards, not the files themselves.

| Status | Meaning |
| --- | --- |
| Draft | Written by the language model and not checked by you. |
| Approved | Checked and approved by you. |

- **Build card** writes a draft. **Approve** approves it. Editing a card keeps its status.
- **Re-generate** writes a new version beside the current card. Compare them, then **Keep current** or **Use re-generated**. A re-generated card that you accept is a draft again.
- **Build N missing cards** writes all missing drafts, one after another.
- Cards are written by the language model that is in use, local or [hosted](language-models.md#what-a-hosted-model-receives).

Approved cards are always usable. Drafts are used only when **Planner may use draft cards** is on, under **Settings**, **Cards**. A new setup install has it on. Turn it off to plan with approved cards only.

## Workflow cards

A workflow needs a usable card before you can plan on it.

| Field | What the planner takes from it |
| --- | --- |
| **Family** | The model family, which decides the LoRAs that fit. |
| **Purpose**, **Best for** | What the workflow is good for. |
| **Prompt style** | Tags, sentences or both, a **Quality prefix** and **Rules**. |
| **Settings** | Recommended and allowed CFG, steps, samplers, schedulers and sizes. |
| **Warnings**, **Examples**, **Notes from the workflow** | Guidance for writing prompts. |
| **Default negative**, **Input images**, **Own LoRAs**, **Models** | Facts read from the workflow. |

Code fills in what it can read from the workflow. The language model writes the rest.

## LoRAs

The app lists the `.safetensors` LoRAs in ComfyUI's LoRA folders, including ComfyUI Desktop's shared model folders. Press **Rescan** after adding files.

A LoRA card holds its kind, **What it does**, **Trigger words**, **Style tags**, **Weight** (recommended and range) and **Usage notes**. Trigger words are only accepted if they are in the file's own data or on Civitai.

Two fields are yours to set:

- **Remove from negative:** tags to take out of the negative prompt when this LoRA is used.
- **The LoRA sets the look:** the LoRA decides the visual style.

The planner uses a LoRA only if it has a usable card, ComfyUI lists it and its family matches the workflow. **LoRAs per job, at most** limits how many. A LoRA you pick with `@` in the request is always used.

**Your tags** group LoRAs for yourself. **Select** tags several at once.

## Civitai

The app can look up a LoRA on [Civitai](https://civitai.com) by its file hash, for its details, example prompts and a preview picture. This needs a Civitai API token in the `CIVITAI_API_TOKEN` environment variable. **Settings**, **Cards** shows whether one was found. Without a token Civitai is not asked, and cards are built from the file's own data.

## Wildcards

**Wildcards** holds your word lists. Import a folder of `.txt` lists (one entry per line) or simple YAML lists. The lists can be switched on and off, and given a role. Importing the same folder again replaces the copy and keeps those settings.

See [Planning](planning.md#wildcards) for how they are used.

## Deleting

Deleting asks you to confirm what will be removed. Your own files, such as LoRAs, models, ComfyUI workflows and wildcard lists, go to the Windows Recycle Bin. The app refuses if that would delete them permanently. The app's own copies are deleted outright.
