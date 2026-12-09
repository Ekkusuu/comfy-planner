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

> **ComfyUI and a language model are not included.** You need a working ComfyUI with the models your workflows use, and a language model: one in GGUF format sized for your graphics card, or a hosted provider or subscription (see below). Everything else is set up by the app.

## Features

- **Plan from a sentence:** a request is split into jobs, each with its LoRAs, settings, a scene plan and one prompt per image, every choice with a one-line reason.
- **You stay in charge:** you choose the workflow, never the model. Any value you change is locked, and a re-plan redoes everything else.
- **Job queue:** live progress and previews; reorder, pause, cancel and retry.
- **Cards for workflows and LoRAs:** a short description the language model drafts and you approve, so the planner knows what each one is good for. LoRA details and preview pictures come from Civitai by file hash.
- **Gallery:** every image keeps its full recipe and can be reused as a new job.
- **Image editing:** upload pictures and run them through an image-edit workflow.
- **Word lists and tag library:** your wildcard lists and a Danbooru tag library give the planner ideas and catch invalid tags; an optional small embeddings model adds search by meaning.
- **Local or hosted language model:** plan with a model on your PC, or connect OpenAI, Google Gemini, OpenCode, DeepSeek, OpenRouter or your own server with an API key or a subscription sign-in, and switch between them in one click (see [Language models](#language-models)).
- **One graphics card for both:** the local language model and ComfyUI take turns. The queue pauses between two images while planning runs, then continues.
- **Guided first start:** finds ComfyUI on your PC and downloads llama.cpp, the embeddings model and the tag library, each checked against a pinned SHA-256.
- **Settings page** for everything in the config file, applied without a restart.
- **MCP server:** AI agents can plan, generate, manage the queue and switch between your connected models through a local endpoint.
- **Tray app:** the app opens in its own window and keeps running in the tray.
- **Updates:** checks GitHub for a new version on request (or at every start, if you turn it on) and installs it from inside the app once you say so. Your settings and data are kept.

## Requirements

- Windows 10 or 11, 64-bit
- An NVIDIA graphics card
- [ComfyUI](https://github.com/comfyanonymous/ComfyUI) with the models your workflows use
- A language model: a GGUF file for the local model, or an account with a hosted provider (an API key or a subscription)

## Language models

Planning, cards and tweaks are done by a language model. It can run on your PC or at a provider you connect.

| Provider | How to connect |
|---|---|
| Local (llama.cpp) | Built in: a GGUF file on your PC, chosen during setup or under **Settings** |
| OpenAI | Sign in with a ChatGPT Plus or Pro subscription, or an API key |
| Google Gemini | Sign in with Google (Gemini subscription), or an API key |
| OpenCode Go, OpenCode Zen, DeepSeek, OpenRouter | API key |
| Custom | Any OpenAI-compatible address, with an optional key |

- **Connecting:** under **Settings**, **Language model**, press **Connect** on a provider and pick how: paste an API key (or name an environment variable that holds it), or sign in in your browser. A key is checked by fetching the provider's model list before it is saved.
- **Choosing a model:** the model picker on the Plan page and in Settings lists the models your connected providers offer, grouped by provider. Switching applies at once.
- **Thinking:** when a model can reason before it answers, a thinking level appears next to it, in that provider's own terms (for example low, medium or high). Which models support it comes from the provider, or from the public [models.dev](https://models.dev) catalogue.
- **Keys and sign-ins** are stored encrypted for your Windows account and are only ever sent to that provider. They never appear in the config file, the logs or the interface.
- **Privacy:** with a hosted model, your requests, workflow notes and card text are sent to that provider, and the app says so wherever it applies. Images are still made locally by ComfyUI.
- **Graphics card:** a hosted model leaves the card to ComfyUI, so the queue does not pause while planning.

## How to use

1. Download `ComfyPlanner-Setup-<version>.exe` from [Releases](https://github.com/Ekkusuu/comfy-planner/releases/latest) and run it. No administrator rights needed.
2. Start **Comfy Planner**. The first time, a short setup finds ComfyUI, downloads what the app needs (about 1 GB) and asks for your local language model. To plan with a hosted provider, connect it afterwards under **Settings**, **Language model** (see below).
3. In the **Library**, import a workflow from ComfyUI and approve its card. Rescan your LoRAs and approve theirs too.
4. On **Plan**, choose the workflow, describe what you want and press **Plan**. Review the jobs, then run them.

A request can be split and shaped with three symbols:

```
for all the images use @InkWash === a knight at a mountain pass --- an empty cabin at night --- 5 dragons
```

`---` splits it into parts planned separately, text before `===` is a rule for every part, and `@` picks a LoRA. The **How it works** page in the app explains the rest.

To update, press **Update now** when the app offers a new version (or after **Check for updates** under **Settings**, **About**). The app downloads the setup, checks it against the release's SHA-256, waits for running jobs and plans if you ask it to, installs and starts again. You can also run the new setup over the old install yourself. Either way your settings and data are kept.

## Use it from an AI agent

Agents can plan, generate and manage the queue through MCP. Add `comfy-planner-mcp.exe`, which sits next to `Comfy Planner.exe`, as a local (stdio) MCP server. The agent starts it, it starts Comfy Planner in the background if the app is not running (no window, tray icon only), and it passes the agent's calls on to the app. The default install folder is `%LOCALAPPDATA%\Programs\Comfy Planner`; use the full path, for example `C:\Users\<you>\AppData\Local\Programs\Comfy Planner\comfy-planner-mcp.exe`.

```json
{
  "mcpServers": {
    "comfy-planner": { "command": "C:\\Users\\<you>\\AppData\\Local\\Programs\\Comfy Planner\\comfy-planner-mcp.exe" }
  }
}
```

In opencode (`opencode.json`):

```json
{
  "mcp": {
    "comfy-planner": {
      "type": "local",
      "command": ["C:\\Users\\<you>\\AppData\\Local\\Programs\\Comfy Planner\\comfy-planner-mcp.exe"]
    }
  }
}
```

If the app is not running, the first call waits until it is up, about 10 seconds. Agents wait for a server to start for a limited time: opencode waits 30 seconds by default (`"timeout": { "startup": 30000 }` on the server, in milliseconds), and other agents have a similar setting. The very first start after installing sets up the Python environment and takes a few minutes, so open Comfy Planner once yourself first, or raise that timeout. The bridge writes its log to `data\logs\mcp-bridge.log`. Closing the agent does not stop the app. **Update now** closes the bridge by itself, so start the agent's MCP server again afterwards. Before running a setup yourself, close the agent, because it keeps the exe open.

If the app is already running, an agent that supports remote servers can also connect to `http://127.0.0.1:8765/mcp` (`"type": "http"`, or `"type": "remote"` in opencode), but then it fails when the app is not running.

## Known issues

- Windows may show a SmartScreen warning the first time you run the setup, because it is not code-signed yet. Choose **More info**, then **Run anyway**.
- **Start ComfyUI** works with ComfyUI Desktop, comfy-cli and installs that have their own `.venv`. With other installs, such as the portable build, start ComfyUI yourself.
- The first start of a new install takes a few minutes while the app creates its Python environment, and needs an internet connection.

## Problems and feedback

Open an [issue](https://github.com/Ekkusuu/comfy-planner/issues) and attach the logs from `data\logs\` (`planner.log`, and `llm-calls.log` for planning problems), with what you did and what happened. The tray menu has **Open logs folder**.

To build the app yourself or send a change, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits

Built on [ComfyUI](https://github.com/comfyanonymous/ComfyUI) and [llama.cpp](https://github.com/ggml-org/llama.cpp). Also uses [FastAPI](https://fastapi.tiangolo.com), [Uvicorn](https://www.uvicorn.org), [HTTPX](https://www.python-httpx.org), [Pydantic](https://docs.pydantic.dev), [Pillow](https://python-pillow.org), [tomlkit](https://github.com/python-poetry/tomlkit), the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), [Svelte](https://svelte.dev), [Vite](https://vite.dev), [Geist](https://vercel.com/font), [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/), [uv](https://github.com/astral-sh/uv) and [Inno Setup](https://jrsoftware.org/isinfo.php). The embeddings model is Google's [EmbeddingGemma](https://huggingface.co/ggml-org/embeddinggemma-300M-GGUF); tag data comes from [Danbooru](https://danbooru.donmai.us). LoRA information comes from [Civitai](https://civitai.com).

## License

Comfy Planner is free software under the [GNU General Public License](LICENSE), version 3 or (at your option) any later version.
