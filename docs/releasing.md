# Releasing

## Steps

1. Set the new version, in the form `<major>.<minor>.<patch>`, in all four files:
   - `pyproject.toml`
   - `ui/package.json`
   - `ui/package-lock.json`
   - `uv.lock` (the `comfy-planner` entry)
2. Run `uv run pytest -q`.
3. Get the change into `main` through a pull request.
4. Tag that commit `v<version>` and push the tag.

```powershell
git tag v1.2.3
git push origin v1.2.3
```

Push tags one at a time. GitHub starts no workflows when more than three tags are pushed together.

## What GitHub Actions does

`.github/workflows/release.yml` runs on a `v<version>` tag, on Windows:

1. Checks that the tag matches the version in `pyproject.toml`.
2. Runs `scripts/build_release.ps1`, which builds the interface and the launcher and then the installer.
3. Creates a GitHub release named `Comfy Planner <version>`, with generated notes and two files: `ComfyPlanner-Setup-<version>.exe` and its `.sha256` file.

The installer carries no Python. The installed app creates its environment from `uv.lock` on first start, so `uv.lock` must be up to date.

## How the app finds the update

- On **Check for updates**, or at start if **Check when the app opens** is on, the app asks GitHub for the latest release of the repository. The request is anonymous, and the answer is kept for an hour.
- Pre-releases are not offered.
- The app downloads the setup and the `.sha256` file from that release, only over HTTPS from GitHub, and checks the hash.
- It then runs the setup silently and starts again.

Keep the two file names as they are: the app looks for them. The repository it asks is the `update_repo` setting; leaving it empty turns updates off.
