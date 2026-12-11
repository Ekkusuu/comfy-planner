"""One error type for everything that can go wrong when talking to an LLM provider, with a plain-words message for the UI.

`kind` says what to do about it:
  login    not signed in, the login expired, or the API key was rejected
  quota    rate limit, out of credit, or the plan's allowance is used up
  refused  the provider declined to answer this request
  model    the model name is unknown to the provider (or not available to this account)
  network  the provider could not be reached
  server   the provider failed (HTTP 5xx) or sent something unreadable
  config   the connection is set up wrong (no key, no model, address not allowed)
"""
from app.llm.secrets import redact

KINDS = ("login", "quota", "refused", "model", "network", "server", "config")


class LlmError(Exception):
    def __init__(self, kind: str, message: str, rate_limited: bool = False, retry_after: float | None = None):
        """`rate_limited`: too much at once, so the same request may work shortly; `retry_after` is the seconds the provider asked for."""
        assert kind in KINDS, kind
        self.kind = kind
        self.rate_limited, self.retry_after = rate_limited, retry_after
        self.message = redact(message)       # whatever ends up in a message, a log or an API answer has no secrets in it
        super().__init__(self.message)


def http_error(provider: str, status: int, text: str, headers=None, signed_in: bool = False) -> LlmError:
    """The LlmError for a failed provider answer. `provider` is the name shown to the user; `signed_in` says whether a login (not a key) was used."""
    detail = _detail(text)
    low = detail.lower()
    if status in (401, 403) and not _is_model_problem(low):
        if signed_in:
            return LlmError("login", f"{provider} didn't accept the login (HTTP {status}). Sign in again in Settings." + _tail(detail))
        return LlmError("login", f"{provider} didn't accept the API key (HTTP {status}). Check the key in Settings." + _tail(detail))
    if status == 402 or "insufficient_quota" in low or "insufficient credit" in low or "out of credit" in low:
        return LlmError("quota", f"{provider}: no credit or allowance left (HTTP {status})." + _tail(detail))
    wait = (headers or {}).get("retry-after")
    seconds = float(wait) if wait and str(wait).isdigit() else None
    if status == 429:
        spent = "usage limit" in low or "usage_limit" in low       # a plan's allowance, not a pace: waiting a moment won't help
        return LlmError("quota", f"{provider}: rate limit or quota reached" + (f"; try again in {wait} s" if seconds is not None else "; try again in a moment") + "." + _tail(detail),
                        rate_limited=not spent, retry_after=seconds)
    if status == 404 or (status == 400 and _is_model_problem(low)):
        return LlmError("model", f"{provider} doesn't know this model, or this account can't use it (HTTP {status})." + _tail(detail))
    if status >= 500:       # 529, or an overloaded answer in words, is a rate limit by another name
        busy = status == 529 or "rate limit" in low or "too many requests" in low
        return LlmError("server", f"{provider} had a problem (HTTP {status}). Try again later." + _tail(detail), rate_limited=busy, retry_after=seconds)
    return LlmError("server", f"{provider} refused the request (HTTP {status})." + _tail(detail))


def network_error(provider: str, e: Exception) -> LlmError:
    return LlmError("network", f"Couldn't reach {provider} ({type(e).__name__}). Check the internet connection.")


def _is_model_problem(low: str) -> bool:
    return "model" in low and any(w in low for w in ("not found", "does not exist", "unknown", "not supported", "no access", "invalid model", "unavailable"))


def _detail(text: str) -> str:
    """The provider's own error message from a JSON error body, else the start of the text."""
    import json
    try:
        data = json.loads(text)
    except ValueError:
        return " ".join(text.split())[:300]
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        err = err.get("message") or err.get("status") or err.get("code")
    if isinstance(err, str):
        return " ".join(err.split())[:300]
    return " ".join(str(data.get("message", "") if isinstance(data, dict) else "").split())[:300]


def _tail(detail: str) -> str:
    return f" It said: {detail}" if detail else ""
