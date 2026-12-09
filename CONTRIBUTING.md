# Contributing to Comfy Planner

Bug reports, ideas and pull requests are welcome.

## Reporting a problem

Open an [issue](https://github.com/Ekkusuu/comfy-planner/issues) with what you did, what you expected and what happened. Attach the logs from `data\logs\`: `planner.log`, and `llm-calls.log` for planning problems. The tray menu has **Open logs folder**. Check the logs for anything private before you attach them; `llm-calls.log` contains your requests and prompts.

## Building from source

Needs Windows, Python 3.12 with [uv](https://github.com/astral-sh/uv), Node.js and PowerShell.

```powershell
git clone https://github.com/Ekkusuu/comfy-planner
cd comfy-planner
copy config\app.example.toml config\app.toml
.\start.ps1                      # installs dependencies, builds the UI, serves http://127.0.0.1:8765
launcher\build.ps1               # builds Comfy Planner.exe and comfy-planner-mcp.exe
scripts\build_release.ps1        # builds the setup (needs Inno Setup 6)
uv run pytest -q                 # runs the tests
```

`config/app.example.toml` documents every setting. Releases are built by GitHub Actions when a `v<version>` tag is pushed.

## Where things are

- `app/`: the FastAPI backend (planning, queue, library, language model providers, MCP server).
- `ui/src/`: the Svelte interface. `DESIGN.md` describes its visual rules.
- `config/`: the example settings, the prompts and the JSON schemas the language model answers in.
- `launcher/`: the Windows launcher, the MCP bridge and the scripts that draw the icons (`make_icons.py`, `make_wordmark.py`).
- `installer/`: the Inno Setup script.
- `tests/`: the test suite.

## Pull requests

- Branch from `main`; changes reach `main` through a pull request.
- Keep a pull request to one change, and say what it changes and why.
- Run `uv run pytest -q` and make sure it passes. Add tests for new behaviour.
- For interface changes, follow `DESIGN.md` and include a screenshot.
- Keep the code plain and readable; prefer a small, clear change over a clever one.
- Never commit keys, tokens or your own `config/app.toml`.
- Contributions are released under the same licence as the project, the [GNU General Public License](LICENSE), version 3 or later.
