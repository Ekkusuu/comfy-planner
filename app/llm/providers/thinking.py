"""The thinking level (off / low / medium / high) turned into each provider's own setting, and clamped to what the model allows.

Mapping from the research notes (section 5). Where a model cannot do a level, the nearest level it can do is used
(`clamp`), so a profile never sends a value the provider would reject. Which models allow what is judged from the model's name;
a name that isn't recognised gets all four levels.
"""
import re

LEVELS = ("off", "low", "medium", "high")


def _version(model: str, pattern: str, default: float) -> float:
    m = re.search(pattern, model.lower())
    return float(m.group(1)) if m else default


def _openai_family(model: str) -> str:
    """none (not a reasoning model) | o (o1, o3, o4-mini: no 'off') | gpt5 (off = minimal) | gpt5x (gpt-5.1 and later: off = none)."""
    m = model.lower()
    if re.match(r"o\d", m):
        return "o"
    if m.startswith("gpt-5"):
        return "gpt5x" if re.match(r"gpt-5\.\d", m) else "gpt5"
    return "none"


def allowed_levels(provider_id: str, model: str) -> list[str]:
    """The levels this model can really do (the UI offers only these)."""
    m = (model or "").lower()
    if provider_id == "openai":
        family = _openai_family(m)
        return ["off"] if family == "none" else list(LEVELS[1:]) if family == "o" else list(LEVELS)
    if provider_id in ("chatgpt", "chatgpt-codex"):
        return list(LEVELS[1:])          # the ChatGPT backend rejects "none" and "minimal"
    if provider_id in ("gemini", "gemini-login"):
        if _version(m, r"gemini-(\d+(?:\.\d+)?)", 2.5) < 2.5:
            return ["off"]               # before 2.5 there is no thinking to set
        if _version(m, r"gemini-(\d+(?:\.\d+)?)", 2.5) >= 3 and "pro" in m:
            return list(LEVELS[1:])      # a 3.x Pro model can't switch thinking off
        return list(LEVELS)
    return list(LEVELS)


def clamp(provider_id: str, model: str, level: str) -> str:
    allowed = allowed_levels(provider_id, model)
    if level in allowed:
        return level
    i = LEVELS.index(level)
    return min(allowed, key=lambda a: (abs(LEVELS.index(a) - i), LEVELS.index(a)))


def chat_params(provider_id: str, model: str, level: str) -> dict:
    """Extra fields of a Chat Completions request body for this level."""
    level = clamp(provider_id, model, level)
    if provider_id == "openai":
        family = _openai_family(model)
        if family == "none":
            return {}
        return {"reasoning_effort": {"off": "none" if family == "gpt5x" else "minimal"}.get(level, level)}
    if provider_id == "deepseek":
        if level == "off":
            return {"thinking": {"type": "disabled"}}
        return {"thinking": {"type": "enabled"}, "reasoning_effort": "low" if level == "low" else "high"}
    if provider_id == "openrouter":
        return {"reasoning": {"effort": "none" if level == "off" else level}}
    return {} if level == "off" else {"reasoning_effort": level}      # OpenCode and custom servers: "off" asks for nothing


def responses_effort(model: str, level: str, provider_id: str = "chatgpt") -> str:
    """The reasoning effort of a Responses request (ChatGPT login: low, medium or high)."""
    return clamp(provider_id, model, level)


def gemini_thinking(model: str, level: str, provider_id: str = "gemini") -> dict | None:
    """generationConfig.thinkingConfig for this level, or None when the model has no thinking setting."""
    m = model.lower()
    version = _version(m, r"gemini-(\d+(?:\.\d+)?)", 2.5)
    if version < 2.5:
        return None
    level = clamp(provider_id, model, level)
    if version >= 3:
        value = {"off": "minimal"}.get(level, level)
        return {"thinkingLevel": value.upper()}
    budgets = {"off": 512 if "pro" in m else 0, "low": 1024, "medium": 8192, "high": 24576}     # a 2.5 Pro model can't go below a small budget
    return {"thinkingBudget": budgets[level]}
