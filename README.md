<p align="center">
<picture>
<source media="(prefers-color-scheme: dark)" srcset="assets/brand/comfy-planner-wordmark-dark.svg">
<img src="assets/brand/comfy-planner-wordmark-light.svg" alt="Comfy Planner" width="340">
</picture>
</p>
<p align="center">A planner and job queue for your ComfyUI workflows, running on your own PC.</p>

Comfy Planner makes your [ComfyUI](https://github.com/comfyanonymous/ComfyUI) workflows easier to use. Pick a workflow, describe what you want in plain words, and a language model plans the jobs (a local one by default): it chooses LoRAs and settings, writes a separate prompt for every image and says why. Code checks every choice before anything is queued, and the queue runs the jobs one after another, so a hundred images can be planned and generated without babysitting.

<p align="center">
<a href="assets/screenshots/plan.png"><img src="assets/screenshots/plan.png" alt="The Plan page: a request, a planned job with its LoRAs, settings, prompts and reasons, and the queue beside it" width="49%"></a>
<a href="assets/screenshots/queue.png"><img src="assets/screenshots/queue.png" alt="The Queue page: a running batch with its preview and progress bars, and the waiting jobs" width="49%"></a><br>
<a href="assets/screenshots/gallery.png"><img src="assets/screenshots/gallery.png" alt="The Gallery page: a grid of images and folders grouped by day" width="32.4%"></a>
<a href="assets/screenshots/viewer.png"><img src="assets/screenshots/viewer.png" alt="The image viewer: a picture beside its request, prompt, LoRAs and settings" width="32.4%"></a>
<a href="assets/screenshots/library.png"><img src="assets/screenshots/library.png" alt="The Library page: a grid of LoRAs with their covers" width="32.4%"></a>
</p>

**[Download the latest version](https://github.com/Ekkusuu/comfy-planner/releases/latest)** · **[Report a problem](https://github.com/Ekkusuu/comfy-planner/issues)**

> **ComfyUI and a language model are not included.** You need a working ComfyUI with the models your workflows use, and a language model: a GGUF file sized for your graphics card to run on your PC, or an API key or subscription with a hosted provider such as OpenAI, Google Gemini, OpenCode, DeepSeek or OpenRouter, connected under **Settings**. Everything else is set up by the app.

## Features

- **Plan from a sentence:** a request is split into jobs, each with its LoRAs, settings, a scene plan and one prompt per image, every choice with a one-line reason.
- **You stay in charge:** you choose the workflow, never the model. Any value you change is locked, and a re-plan redoes everything else.
- **Job queue:** live progress and previews; reorder, pause, stop, remove and retry.
- **Cards for workflows and LoRAs:** a short description the local model drafts and you approve, so the planner knows what each one is good for. LoRA details and preview pictures come from Civitai by file hash.
- **Gallery:** every image keeps its full recipe and can be reused as a new job.
- **Image editing:** upload pictures and run them through an image-edit workflow.
- **Your own image tools:** import a ComfyUI workflow that takes one picture and needs no request, such as one that removes a background or enlarges a picture, and run it on any Gallery picture. Every output is kept in one folder you can download as a ZIP. No such workflow is included.
- **Word lists and tag library:** your wildcard lists and a Danbooru tag library give the planner ideas and catch invalid tags; an optional small embeddings model adds search by meaning.
- **Local or hosted language model:** plan with the model on your PC, or with a hosted provider through an API key or a subscription sign-in. Providers are connected under **Settings**, **Language model**, and the model is chosen there or from the Plan page. With a hosted model the requests, workflow notes and card text are sent to that provider, which the app says wherever it applies; images are still made locally.
- **One graphics card for both:** the language model and ComfyUI take turns. The queue pauses between two images while planning runs, then continues.
- **Guided first start:** finds ComfyUI on your PC and downloads llama.cpp, the embeddings model and the tag library, each checked against a pinned SHA-256.
- **Settings page** for everything in the config file, applied without a restart.
- **MCP server:** AI agents can plan, generate and manage the queue through a local endpoint.
- **Tray app:** the app opens in its own window and keeps running in the tray.
- **Updates:** checks GitHub for a new version on request (or at every start, if you turn it on) and installs it from inside the app once you say so. Your settings and data are kept.

## Requirements

- Windows 10 or 11, 64-bit
- An NVIDIA graphics card
- [ComfyUI](https://github.com/comfyanonymous/ComfyUI) with the models your workflows use
- A language model: a GGUF file for the local model, or an account with a hosted provider

## How to use

1. Download `ComfyPlanner-Setup-<version>.exe` from [Releases](https://github.com/Ekkusuu/comfy-planner/releases/latest) and run it. No administrator rights needed.
2. Start **Comfy Planner**. The first time, a short setup finds ComfyUI, downloads what the app needs (about 1 GB) and asks for your local language model. To use a hosted provider or a subscription instead, press **Connect** on a provider under **Settings**, **Language model**, enter an API key or sign in, then choose its model.
3. In the **Library**, import a workflow from ComfyUI and approve its card. Rescan your LoRAs and approve theirs too.
4. On **Plan**, choose the workflow, describe what you want and press **Plan**. Review the jobs, then run them.

A request can be split and shaped with three symbols:

```
for all the images use @InkWash === a knight at a mountain pass --- an empty cabin at night --- 5 dragons
```

`---` splits it into parts planned separately, text before `===` is a rule for every part, and `@` picks a LoRA. The **How it works** page in the app explains the rest.

To update, press **Update now** when the app offers a new version. Your settings and data are kept. See [Updates](docs/troubleshooting.md#updates).

## Documentation

All pages are listed in [docs/](docs/README.md). The most useful ones:

- [Getting started](docs/getting-started.md): install and first-run setup.
- [Planning](docs/planning.md): requests, jobs, locks and wildcards.
- [Library](docs/library.md): workflows, cards and LoRAs.
- [Language models](docs/language-models.md): local and hosted models.
- [Use it from an AI agent](docs/ai-agents.md): the MCP server and its tools.
- [Troubleshooting](docs/troubleshooting.md): [known issues](docs/troubleshooting.md#known-issues), logs and common problems.
- [Architecture](docs/architecture.md) and [development](docs/development.md): how it works and how to build it.

## Problems and feedback

Open an [issue](https://github.com/Ekkusuu/comfy-planner/issues) and attach the logs from `data\logs\` (`planner.log`, and `llm-calls.log` for planning problems), with what you did and what happened. The tray menu has **Open logs folder**.

To build the app yourself or send a change, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits

Built on [ComfyUI](https://github.com/comfyanonymous/ComfyUI) and [llama.cpp](https://github.com/ggml-org/llama.cpp). Also uses [FastAPI](https://fastapi.tiangolo.com), [Uvicorn](https://www.uvicorn.org), [HTTPX](https://www.python-httpx.org), [Pydantic](https://docs.pydantic.dev), [Pillow](https://python-pillow.org), [tomlkit](https://github.com/python-poetry/tomlkit), the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), [Svelte](https://svelte.dev), [Vite](https://vite.dev), [nspell](https://github.com/wooorm/nspell) with the [SCOWL](http://wordlist.aspell.net) English dictionary, [Geist](https://vercel.com/font), [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/), [uv](https://github.com/astral-sh/uv) and [Inno Setup](https://jrsoftware.org/isinfo.php). The embeddings model is Google's [EmbeddingGemma](https://huggingface.co/ggml-org/embeddinggemma-300M-GGUF); tag data comes from [Danbooru](https://danbooru.donmai.us). LoRA information comes from [Civitai](https://civitai.com).

## License

Comfy Planner is free software under the [GNU General Public License](LICENSE), version 3 or (at your option) any later version.
