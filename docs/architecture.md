# Architecture

## The parts

| Part | Where | What it does |
| --- | --- | --- |
| Launcher | `launcher/Launcher.cs` | Tray app and window (WebView2). Sets up the Python environment with uv and runs the server. |
| Backend | `app/` | FastAPI server on `127.0.0.1:8765`: planning, queue, library, language models, updates. |
| Interface | `ui/src/` | Svelte app, built to static files that the backend serves. |
| MCP server | `app/mcp_server.py` | The `/mcp` endpoint for agents. |
| MCP bridge | `launcher/McpBridge.cs` | A stdio MCP server that starts the app and passes calls to `/mcp`. |
| Installer | `installer/` | Inno Setup script for the per-user setup. |

## How they talk

- The interface calls the backend's HTTP API and gets live updates from one event stream (`/api/events`).
- The backend talks to ComfyUI over its HTTP and websocket API.
- The backend talks to the local `llama-server` over HTTP, or to a hosted provider over HTTPS.
- A second `llama-server`, on the CPU, serves the embeddings model for search by meaning. Without it, plain keyword ranking is used.

## From request to ComfyUI job

1. The interface sends the request and the chosen workflow to `POST /api/plan`. A plan record is returned at once.
2. The plan waits its turn. A local model gets the graphics card: the queue pauses between two images and `llama-server` starts. Planning also waits for jobs started in ComfyUI itself.
3. The model splits the request into jobs, using the workflow card.
4. For each job it chooses LoRAs and wildcard lists, plans the scene, writes the prompts and chooses settings. Every answer is checked by code.
5. The job is stored as **ready**, with one recipe per image, or as a **draft** that says what is wrong.
6. You run it. The job is **queued**.
7. The queue worker fills a copy of the converted workflow from one recipe and sends it to ComfyUI, one image at a time.
8. The finished image is saved under `data/images/` with its recipe.

## Code map

| Folder | Contents |
| --- | --- |
| `app/planning/` | The planning steps, locks, request symbols and checks. |
| `app/library/` | Workflows, cards, LoRAs, Civitai and deleting. |
| `app/llm/` | Local server, hosted providers, schemas, secrets. |
| `app/comfy/` | ComfyUI client, workflow conversion, slot detection, graph filling. |
| `app/queue/` | Jobs, the queue worker, Gallery folders, image tools (`tools.py`) and ZIP downloads (`archive.py`). |
| `app/wildcards/` | Importing and expanding wildcard lists. |
| `app/setup/` | First-run setup and downloads. |
| `app/gpu.py` | The lease that decides who has the graphics card. |
| `app/updates.py`, `app/self_update.py` | Finding and installing updates. |

## Where state lives

| State | Place |
| --- | --- |
| Settings | `config/app.toml`. The Settings page rewrites it, keeping comments. |
| Workflows, jobs, plans, images, cards, LoRA tags and covers, wildcard switches | SQLite, `data/comfy-planner.db` |
| Images, thumbnails, converted workflows, wildcard lists, tag library | Files under `data/` |
| Caches (Civitai answers, file details, embeddings) | `data/cache/` |
| Secrets | `data/credentials/`, encrypted with Windows DPAPI |
| Unsent request text and last workflow | The window's local storage |

After a restart, a job that was running goes back to the queue. A job that was being planned becomes a draft.

## Key decisions

| Decision | Reason |
| --- | --- |
| One lease for the graphics card | A local language model and ComfyUI cannot share it. A hosted model takes no lease on the card. |
| You choose the workflow; the model never does | The workflow decides which image model is used. |
| The planner reads cards, not raw workflows | A card is short, and you can check and correct it. |
| Locked fields are removed from the model's schema | The model cannot change what you fixed. |
| Model output is validated, with one retry and no guessing | A bad answer must be visible, not silently repaired. |
| Third-party text is marked as data | Workflow notes and Civitai text must not act as instructions. |
| Your workflow files are never modified | The app works on its own converted copy. |
| MCP tools call the app's own API routes | Agents and the window follow the same rules. |
| MCP is stateless | Restarting the app loses no agent session. |
| The installer carries no Python | uv creates the environment on first start. |
| The server runs with the environment's Python, not through uv | No extra uv process stays running. |
| The update's setup is started outside the server's process tree | The setup closes the app, which ends that tree. |
