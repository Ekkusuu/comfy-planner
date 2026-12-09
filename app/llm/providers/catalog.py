"""What can be connected, and how each service is called.

Two levels. A *vendor* is what the user clicks in Settings (OpenAI, Google Gemini, DeepSeek ...) and offers the ways to connect it
(`Method`: a browser sign-in, an API key). A *provider* is the service one such way ends up using: its address, the format it speaks and
the hosts that may receive its credentials (OpenAI's API key and the ChatGPT sign-in are two providers of the one vendor).

Every address here is from the research notes (private/docs/llm-providers-research.md); the ones that are in flux are marked.
`hosts` is the allowlist: a key or token for a provider is only ever sent to these hosts (app/llm/net.py enforces it).
A "custom" connection has no fixed host: its allowlist is the host of the address typed when it was connected.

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


# ChatGPT login: shown only when the sign-in has no model list of its own (research appendix B, snapshot of 2026-12-09).
CHATGPT_MODELS = ("gpt-5.6-luna", "gpt-6.2-sol-fast")
# Gemini login: the list the account really has comes from Google (retrieveUserQuota); these are shown only when that call fails.
GEMINI_LOGIN_MODELS = ("gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite")

PROVIDERS: dict[str, Provider] = {p.id: p for p in [
    Provider("local", "Local", "local"),
    # OpenCode: the addresses are in flux (research appendix B.2). The older https://opencode.ai/zen/... paths still work too.
    Provider("opencode-go", "OpenCode Go", "api_key", "chat", "https://opencode.ai/inference/go/openai/v1", frozenset({"opencode.ai"}),
             "https://opencode.ai/inference/go/v1/models", env_hint="OPENCODE_API_KEY"),
    Provider("opencode-zen", "OpenCode Zen", "api_key", "chat", "https://opencode.ai/inference/openai/v1", frozenset({"opencode.ai"}),
             "https://opencode.ai/inference/v1/models", env_hint="OPENCODE_API_KEY"),
    Provider("deepseek", "DeepSeek", "api_key", "chat", "https://api.deepseek.com/v1", frozenset({"api.deepseek.com"}),
             "https://api.deepseek.com/v1/models", env_hint="DEEPSEEK_API_KEY", json=("object", "prompt")),
    Provider("openrouter", "OpenRouter", "api_key", "chat", "https://openrouter.ai/api/v1", frozenset({"openrouter.ai"}),
             "https://openrouter.ai/api/v1/models", env_hint="OPENROUTER_API_KEY"),
    Provider("openai", "OpenAI", "api_key", "chat", "https://api.openai.com/v1", frozenset({"api.openai.com"}),
             "https://api.openai.com/v1/models", env_hint="OPENAI_API_KEY", json=OPENAI_CHAT_JSON),
    # The native API, not the OpenAI-compatible one: it is the one with a guaranteed JSON schema, and the Google login uses the same format.
    Provider("gemini", "Google Gemini", "api_key", "gemini", "https://generativelanguage.googleapis.com/v1beta",
             frozenset({"generativelanguage.googleapis.com"}), "https://generativelanguage.googleapis.com/v1beta/models",
             key_header="x-goog-api-key", env_hint="GEMINI_API_KEY", json=("native", "prompt")),
    Provider("custom", "Custom (OpenAI-compatible)", "api_key", "chat"),
    Provider("chatgpt", "OpenAI", "login", "responses", "https://api.openai.com/v1",
             frozenset({"api.openai.com"}), json=("schema", "tool", "prompt"), known_models=CHATGPT_MODELS),
    # The older Codex login stays in the backend (and its tests) but no vendor offers it: it is not a way to connect in the app.
    Provider("chatgpt-codex", "ChatGPT subscription (Codex login, older)", "login", "responses", "https://chatgpt.com/backend-api/codex",
             frozenset({"chatgpt.com"}), json=("tool", "schema", "prompt"), known_models=CHATGPT_MODELS),
    Provider("gemini-login", "Google Gemini", "login", "gemini", "https://cloudcode-pa.googleapis.com",
             frozenset({"cloudcode-pa.googleapis.com"}), json=("native", "prompt"), known_models=GEMINI_LOGIN_MODELS),
]}


@dataclass(frozen=True)
class Method:
    """One way to connect a vendor: `kind` is "login" (a browser sign-in) or "key" (an API key, typed in or read from an environment variable);
    `provider` is the catalog entry that way uses."""
    kind: str
    label: str
    provider: str


@dataclass(frozen=True)
class Vendor:
    id: str
    label: str
    methods: tuple = ()
    blurb: str = ""            # one short line under the name in the list

    def method(self, kind: str) -> Method | None:
        return next((m for m in self.methods if m.kind == kind), None)


def _key_only(provider_id: str) -> tuple:
    return (Method("key", "API key", provider_id),)


VENDORS: dict[str, Vendor] = {v.id: v for v in [
    Vendor("local", "Local (llama.cpp)", blurb="Runs on this PC while planning."),
    Vendor("openai", "OpenAI", (Method("login", "ChatGPT Plus/Pro (sign in)", "chatgpt"), Method("key", "API key", "openai")),
           "ChatGPT subscription or API key"),
    Vendor("google", "Google Gemini", (Method("login", "Sign in with Google (Gemini subscription)", "gemini-login"), Method("key", "API key", "gemini")),
           "Google sign-in or API key"),
    Vendor("opencode-go", "OpenCode Go", _key_only("opencode-go"), "API key"),
    Vendor("opencode-zen", "OpenCode Zen", _key_only("opencode-zen"), "API key"),
    Vendor("deepseek", "DeepSeek", _key_only("deepseek"), "API key"),
    Vendor("openrouter", "OpenRouter", _key_only("openrouter"), "API key"),
    Vendor("custom", "Custom (OpenAI-compatible)", _key_only("custom"), "Your own server or any OpenAI-style address"),
]}


def vendor(vendor_id: str) -> Vendor:
    try:
        return VENDORS[vendor_id]
    except KeyError:
        raise KeyError(f"Unknown provider '{vendor_id}'") from None


def provider(provider_id: str) -> Provider:
    try:
        return PROVIDERS[provider_id]
    except KeyError:
        raise KeyError(f"Unknown provider '{provider_id}'") from None


def login_providers() -> list[str]:
    """The sign-ins a provider of the app offers. The older Codex login stays in the backend but no provider offers it."""
    return [m.provider for v in VENDORS.values() for m in v.methods if m.kind == "login"]
