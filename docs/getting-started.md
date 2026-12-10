# Getting started

## What you need

- Windows 10 or 11, 64-bit.
- An NVIDIA graphics card.
- [ComfyUI](https://github.com/comfyanonymous/ComfyUI) with the models your workflows use.
- A language model: a GGUF file for the local model, or an account with a hosted provider.

ComfyUI and a language model are not included.

## Install

1. Download `ComfyPlanner-Setup-<version>.exe` from [Releases](https://github.com/Ekkusuu/comfy-planner/releases/latest).
2. Run it. It installs for your user only, to `%LOCALAPPDATA%\Programs\Comfy Planner`. No administrator rights are needed.
3. Start **Comfy Planner**.

The setup installs the WebView2 runtime if it is missing. If that fails, the app opens in your browser at `http://127.0.0.1:8765`.

The first start of a new install takes a few minutes while the app creates its Python environment. It needs an internet connection.

The app opens in its own window and has a tray icon. Closing the window leaves it running. Use **Quit** in the tray menu to stop it.

## First-run setup

The **Set up Comfy Planner** page opens when the app is missing something it needs for local planning, or cannot find ComfyUI. **Skip for now** hides it until the app window is closed. **Run setup again**, under **Settings**, **About**, opens it at any time.

| Step | What you do |
| --- | --- |
| 1. **ComfyUI** | Pick an install under **Found on this computer** (**Use this folder**), or enter the **Address** and **ComfyUI folder**. |
| 2. **Programs and data** | Press **Install everything needed**, then **Download and install**. |
| 3. **Language model** | Enter the path of a GGUF **Model file** and a **Name**, then **Use this model**. |
| 4. **Import your first workflow** | **Open the Library**, or **Finish**. |

Step 2 downloads about 1 GB from GitHub and Hugging Face into the app folder:

- `llama-server` from llama.cpp, with the CUDA libraries it needs.
- A small embeddings model for search by meaning.
- A tag library, and data about tags that do not go together.

A part that is already there is skipped. A stopped download continues from where it was.

The app does not download a language model. **Open models folder** shows where to put one.

## Point it at ComfyUI

The setup looks for ComfyUI Desktop and portable installs in the usual places. It does not search the whole disk.

| Setting | Meaning |
| --- | --- |
| **Address** | Where ComfyUI answers. |
| **Install folder** | The folder that holds `main.py`, `models` and `user`. |
| **Start command** | The `comfy-cli` command used to start installs other than ComfyUI Desktop. |

These are under **Settings**, **ComfyUI**. The app needs the folder to find your saved workflows and LoRAs.

If ComfyUI is not reachable when the app starts, the app tries to start it. See [known issues](troubleshooting.md#known-issues) for the installs it can start.

## Choose a language model

- **Local:** the GGUF file from step 3. More models can be added under **Settings**, **Language model**.
- **Hosted:** under **Settings**, **Language model**, press **Connect** on a provider, enter an API key or sign in, then choose its model.

See [Language models](language-models.md) for the differences.

## Next

1. In the **Library**, import a workflow and approve its card.
2. Rescan your LoRAs and approve their cards.
3. On **Plan**, choose the workflow, describe what you want and press **Plan**.

See [Library](library.md) and [Planning](planning.md).
