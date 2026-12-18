# Use it from an AI agent

Agents can plan, generate and manage the queue through MCP. Add `comfy-planner-mcp.exe`, which sits next to `Comfy Planner.exe`, as a local (stdio) MCP server. The agent starts it, it starts Comfy Planner in the background if the app is not running (no window, tray icon only), and it passes the agent's calls on to the app. The default install folder is `%LOCALAPPDATA%\Programs\Comfy Planner`; use the full path, for example `C:\Users\<you>\AppData\Local\Programs\Comfy Planner\comfy-planner-mcp.exe`.

## Configuration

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

## Starting and stopping

Opening an agent does not start the app: the bridge answers the agent's start-up messages from `data\mcp-cache.json`, the app's answers saved the last time it ran. The first tool call starts the app if it is not running and waits until it is up, about 10 seconds. The very first time, and after an update, there are no saved answers yet, so the app starts as soon as the agent opens. Agents wait for a server to start for a limited time: opencode waits 30 seconds by default (`"timeout": { "startup": 30000 }` on the server, in milliseconds), and other agents have a similar setting. The very first start after installing sets up the Python environment and takes a few minutes, so open Comfy Planner once yourself first, or raise that timeout.

The bridge writes its log to `data\logs\mcp-bridge.log`. Closing the agent does not stop the app. **Update now** closes the bridge by itself, so start the agent's MCP server again afterwards. Before running a setup yourself, close the agent, because it keeps the exe open.

## Connecting without the bridge

If the app is already running, an agent that supports remote servers can also connect to `http://127.0.0.1:8765/mcp` (`"type": "http"`, or `"type": "remote"` in opencode), but then it fails when the app is not running.

The endpoint only answers requests from this computer.

## Tools

| Area | Tools | What they do |
| --- | --- | --- |
| State | `get_status`, `start_comfyui`, `list_workflows`, `list_loras` | Check the app and ComfyUI, and see what can be used. |
| Making images | `upload_image`, `generate_images`, `plan_images`, `wait_for_results`, `get_plan`, `cancel_plan` | `generate_images` plans and queues. `plan_images` only plans. |
| Image tools | `run_image_tool` | Runs a workflow of kind `image-tool` on one picture, with no request text. See below. |
| Jobs | `list_jobs`, `get_job`, `create_job`, `queue_job`, `queue_batch`, `cancel_job`, `remove_job`, `retry_job`, `tweak_job`, `replan_job` | Manage jobs. `create_job` does not use the language model. |
| Queue | `get_queue`, `pause_queue`, `resume_queue` | Control the queue. |
| Images | `list_images`, `get_image` | Find and view results. |
| Settings and models | `get_settings`, `update_settings`, `list_language_models`, `switch_language_model` | Read and change settings, and choose the language model. |
| Cards | `list_cards`, `get_card`, `update_card`, `build_card`, `approve_card`, `accept_card`, `reject_card` | Manage workflow and LoRA cards. |

`wait_for_results` returns after less than a minute. The agent calls it again until it reports that the work is finished. Give it `plan_id` for a plan, or `job_id` for an image tool's job.

### Image tools

`list_workflows` marks workflows that take one picture and no request as `"kind": "image-tool"` (see [Image tools](library.md#image-tools)). `generate_images` and `plan_images` refuse them. `run_image_tool(workflow_id, image_id)` runs one on a finished Gallery image, or `run_image_tool(workflow_id, input_image)` on a name returned by `upload_image`. It queues one job and returns `job_id`; `wait_for_results(job_id=...)` reports on it. Every picture the tool makes is a finished image of that job, listed in order with its `label` and file path, and the app shows them as one Gallery folder.

The tools follow the same rules as the app window.

## What agents cannot do

- Delete files, or any record other than a job. `remove_job` takes a job away; its finished images stay in the Gallery.
- Import workflows or download models.
- Connect or disconnect language model providers, or read keys.
- Install updates.
- Change the settings that name a program to run or the address of ComfyUI.
