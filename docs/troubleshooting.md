# Troubleshooting

## Known issues

- Windows may show a SmartScreen warning the first time you run the setup, because it is not code-signed yet. Choose **More info**, then **Run anyway**.
- **Start ComfyUI** works with ComfyUI Desktop, comfy-cli and installs that have their own `.venv`. With other installs, such as the portable build, start ComfyUI yourself.
- The first start of a new install takes a few minutes while the app creates its Python environment, and needs an internet connection.

## Logs

Logs are in `data\logs\` in the app folder. The tray menu has **Open logs folder**.

| File | Contents |
| --- | --- |
| `planner.log` | Planning, queue and app messages. |
| `llm-calls.log` | One line per language model call. With **Keep the text of language model calls in the log** on, also every request and raw answer, which contain your requests and prompts. |
| `app.log` | Output of the app's server. |
| `launcher.log` | Starting and stopping the app. |
| `mcp-bridge.log` | The bridge used by [agents](ai-agents.md). |
| `update-setup.log` | The setup run by an in-app update. |

## Where data and settings live

The app folder of a setup install is `%LOCALAPPDATA%\Programs\Comfy Planner`.

| Path in the app folder | Contents |
| --- | --- |
| `config\app.toml` | Settings. |
| `config\prompts\` | The instructions given to the language model. |
| `data\comfy-planner.db` | Workflows, cards, jobs, plans and image records. |
| `data\images\` | Generated images, in one folder per day. |
| `data\workflows\` | Converted copies of imported workflows. |
| `data\wildcards\` | Copies of your wildcard lists. |
| `data\credentials\` | Provider keys and sign-ins, encrypted. |
| `data\backups\` | Prompt files replaced by an upgrade. |
| `models\` | Models downloaded by the setup. A good place for your GGUF file. |
| `tools\` | `llama-server`. |

An upgrade keeps your settings and data. It replaces `config\prompts\` and backs up the old files first. Uninstalling asks whether to delete your data, models and settings. The default is to keep them.

Most settings can be changed on the **Settings** page and apply without a restart. The **Set when the app starts** section lists the ones that need an edit of `config\app.toml` and a restart.

## Updates

To update, press **Update now** when the app offers a new version (or after **Check for updates** under **Settings**, **About**). The app downloads the setup, checks it against the release's SHA-256, waits for running jobs and plans if you ask it to, installs and starts again. You can also run the new setup over the old install yourself. Either way your settings and data are kept.

- **Check when the app opens** looks for a new version at every start. It is off by default.
- In-app updates work for setup installs, not for a copy run from source.
- If an update does not finish, the next start says so. See `update-setup.log`.

## Common problems

| Problem | What to check |
| --- | --- |
| "ComfyUI isn't reachable" | Start ComfyUI, or press **Start ComfyUI**. Check **Settings**, **ComfyUI**, **Address**. The queue continues once ComfyUI answers. |
| A plan stays at "Waiting for ComfyUI" | Planning with a local model also waits for jobs started in ComfyUI itself. Let them finish, or press **Cancel**. |
| "ComfyUI busy" | Nothing to do. ComfyUI answers slowly while it loads a model or makes an image; the app waits for it. |
| A workflow is not offered on **Plan** | It must be **Ready** and have a [usable card](library.md#cards). |
| A workflow is not **Ready** | Add the missing model file or node in ComfyUI, then **Rescan** in the Library. |
| A LoRA is never chosen | It needs a usable card, a family that matches the workflow, and to be listed by ComfyUI. |
| "llama-server not found" | Run **Run setup again** under **Settings**, **About**, or set the path under **Advanced model settings**. |
| "LLM model file not found" | Choose the GGUF file again under **Settings**, **Language model**. |
| The local model does not become ready, or exits while loading | The graphics card is probably out of memory. Use a smaller model or a smaller **Context size**. |
| "Something is already answering on" the model's address | Close the other `llama-server` process. |
| The setup page opens at every start with a hosted model | It also checks for a local model. Press **Skip for now**. |
| LoRA cards have no Civitai details | Set `CIVITAI_API_TOKEN`. See [Civitai](library.md#civitai). |

## Reporting a problem

Open an [issue](https://github.com/Ekkusuu/comfy-planner/issues) with the logs. See [Contributing](../CONTRIBUTING.md#reporting-a-problem).
