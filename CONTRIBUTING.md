# Contributing to Comfy Planner

Bug reports, ideas and pull requests are welcome.

## Reporting a problem

Open an [issue](https://github.com/Ekkusuu/comfy-planner/issues) with what you did, what you expected and what happened. Attach the logs from `data\logs\`: `planner.log`, and `llm-calls.log` for planning problems. The tray menu has **Open logs folder**. For a planning problem, turn on **Keep the text of language model calls in the log** under **Settings**, try again, and attach that `llm-calls.log`. Check the logs for anything private before you attach them; with that setting on, `llm-calls.log` contains your requests and prompts.

## Building from source

See [Development](docs/development.md) for [building from source](docs/development.md#building-from-source), running the tests and [where things are](docs/development.md#where-things-are).

## Pull requests

- Branch from `main`; changes reach `main` through a pull request.
- Keep a pull request to one change, and say what it changes and why.
- Run `scripts\check.ps1` (the tests and the UI build) and make sure it passes. Add tests for new behaviour and for every bug you fix; see [Testing](docs/testing.md).
- For interface changes, follow `DESIGN.md` and include a screenshot.
- Keep the code plain and readable; prefer a small, clear change over a clever one.
- Never commit keys, tokens or your own `config/app.toml`.
- Contributions are released under the same licence as the project, the [GNU General Public License](LICENSE), version 3 or later.
