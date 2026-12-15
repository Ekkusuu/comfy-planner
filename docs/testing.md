# Testing

The tests are in `tests/` and use pytest. They run without ComfyUI, a GPU, a language model or a network connection, so they give the same answer on every machine.

## What runs when

| Command | What | When |
| --- | --- | --- |
| `scripts\check.ps1` | All tests, then the UI build | Before every push |
| `scripts\check.ps1 -NoUi` | All tests | While working on the backend |
| `scripts\check.ps1 -k <words>` or `uv run pytest -q tests\test_<area>.py` | Only the matching tests | While working on one area |
| `.github/workflows/check.yml` | The same as `scripts\check.ps1`, on Windows | Every push to `main`, or by hand from the Actions tab |

Each test has a 60 second time limit, so a hung test fails instead of blocking the run. Async tests need no marker (`asyncio_mode = "auto"`).

## What the tests stand in for

Nothing in the suite reaches a real service or the user's files. Shared fixtures in `tests/conftest.py` replace them:

| Real thing | Stand-in |
| --- | --- |
| ComfyUI | `FakeComfy`: records the graphs it is sent, and can be down, fail or hold a job until released |
| `object_info` and workflows | `tests/fixtures/`: synthetic workflows with neutral names, kept by hand (see `tests/make_fixtures.py`) |
| The data folder | A temporary folder for each test, and an in-memory database |
| The Recycle Bin | `FakeRecycleBin`, used by every test automatically |
| `nvidia-smi` | A stub, used by every test automatically |
| llama-server | `tests/fake_llama_server.py`, which only answers `/health` |
| Language model providers and stored keys | `tests/llm_fakes.py`: a router of fake HTTP answers and a key store with a fake Windows protection; no real key or token |
| The content rules | `tests/content_probes.py`: placeholder words loaded through the real loader. `tests/test_content_rules.py` checks the real rules file separately |

A new test that needs one of these uses the fixture rather than the real thing. A test that would need a real ComfyUI, GPU or provider belongs in a manual check, not in the suite.

## What deserves a test

A test belongs in the suite when it guards one of these:

- **A bug that was fixed.** Every fix comes with a test that fails without the fix, so the bug cannot come back unnoticed.
- **Data safety.** Nothing the user made is lost, overwritten or sent somewhere it should not go: images, cards, settings, keys.
- **A rule the app promises.** For example: content rules apply everywhere, an agent cannot change program settings, a provider keeps no history, planning waits while ComfyUI is busy.
- **A contract with the outside.** The shape of what is sent to ComfyUI, a provider or an MCP client.

Prefer adding a case to an existing test file for the same area over a new file. Leave out tests of colours, layout, exact wording of messages, timing, or a library's own behaviour.

## Writing a test

- Name the test as a sentence about the behaviour: `test_cancelled_job_generates_no_more_images`, not `test_cancel_2`.
- Put it in the file for its area (`test_queue.py`, `test_gpu.py`, `test_llm_providers.py` and so on); a new file is for a new area.
- Use the fixtures (`config`, `db`, `library`, `store`, `worker`, `comfy`) instead of building the app by hand.
- Wait on an event or a fake's state, not on `sleep`, so the test stays fast and does not flake.
- Check that the test fails without the change it covers.

## What is not covered

These parts have no automatic tests and are checked by hand before a release:

- **The interface** (`ui/src`). The check only builds it. After a UI change, use the app.
- **The launcher and the installer** (`launcher/`, `installer/`). Install the built setup over an existing install and check that the app starts and updates.
- **A real ComfyUI, GPU and providers.** Generate a few images with a local model and, if possible, a hosted one.
