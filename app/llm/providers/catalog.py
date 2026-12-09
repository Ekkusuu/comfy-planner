"""The providers a profile can use: where they live, how they are called, and which hosts may receive their credentials.

Every address here is from the research notes (private/docs/llm-providers-research.md); the ones that are in flux are marked.
`hosts` is the allowlist: a key or token for a provider is only ever sent to these hosts (app/llm/net.py enforces it).
A "custom" profile has no fixed host: its allowlist is the host of the address typed in the profile.

kind:  local    the built-in llama.cpp server
       api_key  an API key (typed in the app and stored encrypted, or read from a Windows user environment variable)
       login    a subscription login (browser sign-in; the tokens are stored encrypted)
api:   chat      OpenAI Chat Completions format
       responses the OpenAI Responses API (ChatGPT login)
       gemini    Google's native generateContent (API key, or wrapped for Code Assist with a Google login)

`json` lists the ways to ask for JSON, strongest first (see app/llm/providers/base.py): a provider starts with the first and
steps down when it refuses a request for that reason.
"""
from dataclasses import dataclass

OPENAI_CHAT_JSON = ("schema_strict", "schema", "object")
GENERIC_CHAT_JSON = ("schema_strict", "object", "prompt")


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    kind: str
    api: str = ""
    base_url: str = ""
    hosts: frozenset = frozenset()
    models_url: str = ""
    key_header: str = "authorization"          # "authorization" (Bearer) or "x-goog-api-key"
    env_hint: str = ""                         # the usual name of the environment variable that holds this provider's key
    json: tuple = GENERIC_CHAT_JSON
    known_models: tuple = ()                   # shown when the provider has no live list (subscriptions)
    headers: tuple = ()                        # fixed extra request headers, as (name, value) pairs
    note: str = ""


# ChatGPT login: model names are a snapshot of 2026-12-09 (research appendix B); the model field also accepts any other name.
CHATGPT_MODELS = ("gpt-5.6-luna", "gpt-6.2-sol-fast")
# Gemini login: the list the account really has comes from Google (retrieveUserQuota); these are shown only when that call fails.
GEMINI_LOGIN_MODELS = ("gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite")

PROVIDERS: dict[str, Provider] = {p.id: p for p in [
    Provider("local", "Local (llama.cpp)", "local"),
    # OpenCode: the addresses are in flux (research appendix B.2). The older https://opencode.ai/zen/... paths still work too.
    Provider("opencode-go", "OpenCode Go", "api_key", "chat", "https://opencode.ai/inference/go/openai/v1", frozenset({"opencode.ai"}),
             "https://opencode.ai/inference/go/v1/models", env_hint="OPENCODE_API_KEY"),
    Provider("opencode-zen", "OpenCode Zen", "api_key", "chat", "https://opencode.ai/inference/openai/v1", frozenset({"opencode.ai"}),
             "https://opencode.ai/inference/v1/models", env_hint="OPENCODE_API_KEY"),
    Provider("deepseek", "DeepSeek", "api_key", "chat", "https://api.deepseek.com/v1", frozenset({"api.deepseek.com"}),
             "https://api.deepseek.com/v1/models", env_hint="DEEPSEEK_API_KEY", json=("object", "prompt")),
    Provider("openrouter", "OpenRouter", "api_key", "chat", "https://openrouter.ai/api/v1", frozenset({"openrouter.ai"}),
             "https://openrouter.ai/api/v1/models", env_hint="OPENROUTER_API_KEY"),
    Provider("openai", "OpenAI API", "api_key", "chat", "https://api.openai.com/v1", frozenset({"api.openai.com"}),
             "https://api.openai.com/v1/models", env_hint="OPENAI_API_KEY", json=OPENAI_CHAT_JSON),
    # The native API, not the OpenAI-compatible one: it is the one with a guaranteed JSON schema, and the Google login uses the same format.
    Provider("gemini", "Gemini API key", "api_key", "gemini", "https://generativelanguage.googleapis.com/v1beta",
             frozenset({"generativelanguage.googleapis.com"}), "https://generativelanguage.googleapis.com/v1beta/models",
             key_header="x-goog-api-key", env_hint="GEMINI_API_KEY", json=("native", "prompt")),
    Provider("custom", "Custom (OpenAI-compatible address)", "api_key", "chat", note="Any server that speaks the OpenAI Chat Completions format."),
    Provider("chatgpt", "ChatGPT subscription (Sign in with ChatGPT)", "login", "responses", "https://api.openai.com/v1",
             frozenset({"api.openai.com"}), json=("schema", "tool", "prompt"), known_models=CHATGPT_MODELS),
    Provider("chatgpt-codex", "ChatGPT subscription (Codex login, older)", "login", "responses", "https://chatgpt.com/backend-api/codex",
             frozenset({"chatgpt.com"}), json=("tool", "schema", "prompt"), known_models=CHATGPT_MODELS),
    Provider("gemini-login", "Gemini subscription (Gemini CLI login)", "login", "gemini", "https://cloudcode-pa.googleapis.com",
             frozenset({"cloudcode-pa.googleapis.com"}), json=("native", "prompt"), known_models=GEMINI_LOGIN_MODELS),
]}


def provider(provider_id: str) -> Provider:
    try:
        return PROVIDERS[provider_id]
    except KeyError:
        raise KeyError(f"Unknown provider '{provider_id}'") from None


def login_providers() -> list[str]:
    return [p.id for p in PROVIDERS.values() if p.kind == "login"]
