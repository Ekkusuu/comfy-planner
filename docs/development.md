# Development

## Building from source

Needs Windows, Python 3.12 with [uv](https://github.com/astral-sh/uv), Node.js and PowerShell.

```powershell
git clone https://github.com/Ekkusuu/comfy-planner
cd comfy-planner
copy config\app.example.toml config\app.toml
.\start.ps1                      # installs dependencies, builds the UI, serves http://127.0.0.1:8765
launcher\build.ps1               # builds Comfy Planner.exe and comfy-planner-mcp.exe
scripts\build_release.ps1        # builds the setup (needs Inno Setup 6)
scripts\check.ps1               # runs the tests and builds the UI, as CI does
```

`config/app.example.toml` documents every setting. Releases are built by GitHub Actions when a `v<version>` tag is pushed; see [Releasing](releasing.md).

Quit Comfy Planner before `launcher\build.ps1` or `scripts\build_release.ps1`: a running exe cannot be replaced. `launcher\build.ps1` also creates a Desktop shortcut; `-NoShortcut` skips it.

## Tests

```powershell
scripts\check.ps1             # the tests, then the UI build
scripts\check.ps1 -NoUi       # the tests only
scripts\check.ps1 -k gpu      # extra arguments go to pytest
uv run pytest -q              # pytest alone
```

The tests are in `tests/`. Shared fixtures replace ComfyUI with a fake client, so no GPU or running ComfyUI is needed. Each test has a 60 second time limit.

GitHub Actions runs the same checks on Windows for every push to `main` (`.github/workflows/check.yml`); the result shows next to the commit on GitHub. Run `scripts\check.ps1` before pushing so a failure shows up locally first. [Testing](testing.md) covers what the tests stand in for and what deserves a test.

## The interface

`start.ps1` builds the interface only when `ui\dist` is missing. After changing it, build again:

```powershell
cd ui
npm ci
npm run build
```

`npm run dev` starts Vite's development server on port 5173. It passes `/api` calls to the app on port 8765, so keep the app running. Follow [DESIGN.md](../DESIGN.md) for visual changes.

## Where things are

- `app/`: the FastAPI backend (planning, queue, library, language model providers, MCP server).
- `ui/src/`: the Svelte interface. `DESIGN.md` describes its visual rules.
- `config/`: the example settings, the prompts and the JSON schemas the language model answers in.
- `launcher/`: the Windows launcher, the MCP bridge and the scripts that draw the icons (`make_icons.py`, `make_wordmark.py`).
- `installer/`: the Inno Setup script.
- `tests/`: the test suite.
- `scripts/`: the release build and maintenance scripts (below).
- `docs/`: these pages.

See [Architecture](architecture.md) for how the parts work together.

## Maintenance scripts

| Script | What it does |
| --- | --- |
| `scripts/update_taglib.py` | Downloads the tag library into `data/taglib`. Run with `uv run python scripts/update_taglib.py`. |
| `scripts/build_contradictions.py` | Builds the data about tags that do not go together, from tag co-occurrence counts. |
| `scripts/remove_workflow.py` | Removes a workflow from the app and keeps its history. |
