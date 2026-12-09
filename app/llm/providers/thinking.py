"""Thinking: which levels a model offers, and the request field each level becomes.

Levels are in the provider's own words (OpenAI: none, low, medium, high, xhigh; DeepSeek: off, on, then its efforts; Gemini 3: low, high ...)
and the app offers only what the model supports. Where that comes from, best first:
  1. what the provider's own model list says about the model (OpenRouter `supported_parameters`, a Gemini model's `thinking`, the
     reasoning levels of the ChatGPT sign-in's list);
  2. the public models.dev catalogue (providers/modelsdev.py): `reasoning` and `reasoning_options` of the model;
  3. when neither is available, the model's name (`by_name`), which is only a guess, and says nothing at all about a custom server.
A model with no thinking control has no `Thinking`: the UI shows no selector and nothing is sent. The empty level "" is the provider's
own default: nothing is sent.
"""
import re
from dataclasses import dataclass

EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
OFF, ON = "off", "on"
BUDGETS = {"low": 1024, "medium": 8192, "high": 24576}          # Gemini 2.5: a level is a token budget (off is 0)
FAMILIES = {"openai": "openai", "chatgpt": "chatgpt", "chatgpt-codex": "chatgpt", "gemini": "gemini", "gemini-login": "gemini",
            "deepseek": "deepseek", "openrouter": "openrouter", "opencode-go": "opencode", "opencode-zen": "opencode", "custom": "custom"}


@dataclass(frozen=True)
class Thinking:
    levels: tuple
    default: str = ""           # the level the provider uses when none is sent, when it says so; "" when it doesn't

    def to_dict(self) -> dict:
        return {"levels": list(self.levels), "default": self.default}

    def allows(self, level: str) -> bool:
        return level == "" or level in self.levels


def describe(provider_id: str, model_id: str, entry: dict | None = None, listed: dict | None = None) -> Thinking | None:
    """The thinking control of a model, or None when it has none.
    `entry`: the model's models.dev record. `listed`: what the provider's own list says: {"reasoning": bool} or {"levels": [...], "default": str}."""
    family = FAMILIES.get(provider_id, "custom")
    if family == "custom":
        return None
    if listed is not None and listed.get("levels") is not None:
        return Thinking(tuple(listed["levels"]), listed.get("default") or "") if listed["levels"] else None
    if listed is not None:
        if not listed.get("reasoning"):
            return None
    elif entry is not None and not entry.get("reasoning"):
        return None
    levels = from_options(family, (entry or {}).get("options") or []) or by_name(family, model_id)
    if not levels and listed is not None and family == "openrouter":
        levels = ("low", "medium", "high")                # OpenRouter says it reasons and has no more to say
    return Thinking(tuple(levels)) if levels else None


def from_options(family: str, options: list) -> tuple:
    """The levels a models.dev `reasoning_options` list gives for an API family; () when it gives none this family can use."""
    effort = next((tuple(o["values"]) for o in options if o.get("type") == "effort" and o.get("values")), ())
    toggle = any(o.get("type") == "toggle" for o in options)
    budget = any(o.get("type") == "budget_tokens" for o in options)
    if family in ("openai", "opencode", "chatgpt"):          # reasoning_effort only: an on/off switch or a budget has no field here
        return tuple(v for v in effort if not (family == "chatgpt" and v in ("none", "minimal")))
    if family in ("deepseek", "openrouter", "gemini"):
        if family == "gemini" and budget and not effort:
            return ((OFF,) if toggle else ()) + tuple(BUDGETS)
        off = (OFF,) if toggle and not {"none", OFF} & set(effort) else ()
        return off + (effort or ((ON,) if toggle else ()))
    return ()


def _version(model: str, pattern: str, default: float | None) -> float | None:
    m = re.search(pattern, model.lower())
    return float(m.group(1)) if m else default


def by_name(family: str, model_id: str) -> tuple:
    """A guess from the name alone, for when no list and no catalogue says anything."""
    m = model_id.lower()
    if family == "openai":
        if re.match(r"o\d", m):
            return ("low", "medium", "high")
        if m.startswith("gpt-5"):
            minor = _version(m, r"^gpt-5\.(\d+)", None)
            if minor is None:
                return ("minimal", "low", "medium", "high")
            return ("none", "low", "medium", "high") + (("xhigh",) if minor >= 2 else ())
        return ()
    if family == "chatgpt":
        return ("low", "medium", "high")
    if family == "deepseek":
        return (OFF, ON) if "deepseek" in m else ()
    if family == "gemini":
        version = _version(m, r"gemini-(\d+(?:\.\d+)?)", 2.5)
        if version < 2.5:
            return ()
        if version >= 3:
            return ("low", "high") if "pro" in m else ("minimal", "low", "medium", "high")
        return tuple(BUDGETS) if "pro" in m else (OFF, *BUDGETS)           # a 2.5 Pro model can't switch thinking off
    return ()


# ---------- the request field of a level ----------

def chat_params(provider_id: str, level: str) -> dict:
    """Extra fields of a Chat Completions request body for this level. Nothing for "" or a word the provider has no field for."""
    family = FAMILIES.get(provider_id, "custom")
    if not level or not (level in EFFORTS or level in (OFF, ON)):
        return {}
    if family == "deepseek":
        if level in (OFF, ON):
            return {"thinking": {"type": "disabled" if level == OFF else "enabled"}}
        return {"thinking": {"type": "enabled"}, "reasoning_effort": level}
    if family == "openrouter":
        return {"reasoning": {"enabled": level == ON}} if level in (OFF, ON) else {"reasoning": {"effort": level}}
    return {"reasoning_effort": level} if level in EFFORTS else {}


def responses_effort(level: str) -> str | None:
    """The reasoning effort of a Responses request (ChatGPT sign-in), or None to send none."""
    return level if level in EFFORTS else None


def gemini_thinking(model: str, level: str) -> dict | None:
    """generationConfig.thinkingConfig for this level, or None to send none. Gemini 3 and later take a level, 2.5 a token budget."""
    if not level:
        return None
    version = _version(model, r"gemini-(\d+(?:\.\d+)?)", 2.5)
    if version >= 3:
        return {"thinkingLevel": level.upper()} if level in EFFORTS and level != "none" else None
    if level == OFF:
        return {"thinkingBudget": 0}
    return {"thinkingBudget": BUDGETS[level]} if level in BUDGETS else None
