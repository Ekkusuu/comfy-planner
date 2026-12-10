# Language models

A language model plans jobs and writes cards. Images are always made by your ComfyUI.

## Local or hosted

| | Local | Hosted |
| --- | --- | --- |
| Runs | On your PC, with llama.cpp's `llama-server` | At the provider |
| Needs | A GGUF file that fits your graphics card | An API key or a subscription sign-in |
| Your text | Stays on the PC | Is sent to the provider |
| Graphics card | Takes turns with ComfyUI | Left to ComfyUI; the queue keeps running |

## The local model

The server is started when planning or card building needs it, and stopped before images are made. If no image is waiting, it stays loaded for a short time so the next plan starts sooner.

**Settings**, **Language model**, **Local model** holds the model, **Context size** and **Add another model**. **Advanced model settings** holds the `llama-server` path, **Layers on the GPU**, the wait times and extra options.

## Connecting a provider

| Provider | How to connect |
| --- | --- |
| OpenAI | ChatGPT Plus/Pro sign-in, or API key |
| Google Gemini | Google sign-in for a Gemini subscription, or API key |
| OpenCode Go, OpenCode Zen, DeepSeek, OpenRouter | API key |
| Custom (OpenAI-compatible) | Address (`https`, or `http` on this PC) and an optional key |

1. Under **Settings**, **Language model**, press **Connect** on a provider.
2. For a key, paste it into **API key**, or choose **Use an environment variable instead** and enter the **Variable name** of a Windows user variable.
3. For a subscription, press **Sign in** and finish in the browser. If the browser is on another PC, use **Signing in from another PC?**.

The app fetches the provider's model list to check the connection. If that fails, nothing is saved.

Keys and sign-ins are saved encrypted with Windows data protection, under `data\credentials\`. They are not written to the settings file, and they are removed from logs. With an environment variable, the app saves only its name.

**Disconnect** removes a provider. If it was in use, the local model takes over.

## Choosing a model and a thinking level

Choose under **Settings**, **Language model**, **Model in use**, or from the model menu on **Plan**.

- The model list comes from the provider. You do not type model names.
- **Thinking** offers the levels the chosen model supports, in the provider's own words. It is hidden for models without such a control, and for custom servers.
- The model cannot be changed while planning or a card build is running.

## What a hosted model receives

Your requests, workflow notes and card text. The app says so wherever it applies. Choose a local model to keep them on your PC.

## How answers are checked

Every question to the model comes with a strict JSON schema for the answer. The app also validates the answer itself.

| What happens | What the app does |
| --- | --- |
| The provider does not accept the way the schema was sent | It tries a weaker way the provider does accept. |
| The answer is invalid or cut off | It asks once more, with the error. |
| The second answer is still invalid | It does not guess. The job or card is marked as needing attention. |
| The model declines to answer | The message says so. The same request is not sent again by itself. |
| Sign-in, quota, network or server error | The message says which. Fix it, then retry. |

Text that comes from other people, such as workflow notes and Civitai descriptions, is given to the model as data, with a rule not to follow instructions in it.

The full requests and raw answers are in `data\logs\llm-calls.log`.
