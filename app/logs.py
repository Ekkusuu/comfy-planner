"""Log files for troubleshooting, in data/logs/ (next to app.log, which the launcher writes from the server's output).

  planner.log    what the app itself reports: planning steps, LLM attempts and how long they took, the queue worker,
                 card builds, GPU hand-overs, warnings and errors (with tracebacks).
  llm-calls.log  one line per LLM call: time, task, attempt, model, duration, token counts when the provider gives them, and
                 how it ended. With the setting `llm_log_content` on, each call also has the request the LLM got (inputs filled
                 into the prompt file), its raw reply exactly as it came back and the full outcome. Use that when a plan looks wrong.

Everything written to either file goes through app.llm.secrets.redact: keys and tokens never reach a log.

Both rotate: when a file reaches its size limit it is renamed to .1 (then .2, ...) and a new one starts, so they never
grow without limit. The text of LLM calls, when kept, holds your requests and the cards; nothing in a log is sent anywhere.
"""
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.llm.secrets import redact

APP_LOGGERS = ("app", "llm", "planning", "worker", "cards", "gpu")
APP_LOG = "planner.log"
LLM_LOG = "llm-calls.log"
MB = 1024 * 1024

llm_calls = logging.getLogger("llm.calls")      # written only to llm-calls.log
llm_calls.propagate = False

_handlers: list[tuple[logging.Logger, logging.Handler]] = []


class RedactingFormatter(logging.Formatter):
    """Formats like logging.Formatter, then blanks secrets (also in the traceback)."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(logs_dir: Path):
    """Attach the two log files. Calling it again (a new app in the tests) moves them to the new folder."""
    close_logging()
    logs_dir.mkdir(parents=True, exist_ok=True)
    app_file = RotatingFileHandler(logs_dir / APP_LOG, maxBytes=5 * MB, backupCount=3, encoding="utf-8")
    app_file.setFormatter(RedactingFormatter("%(asctime)s %(levelname)-7s %(name)-8s %(message)s", "%Y-%m-%d %H:%M:%S"))
    for name in APP_LOGGERS:
        logger = logging.getLogger(name)
        logger.setLevel(logging.INFO)
        _attach(logger, app_file)
    calls_file = RotatingFileHandler(logs_dir / LLM_LOG, maxBytes=10 * MB, backupCount=5, encoding="utf-8")
    calls_file.setFormatter(RedactingFormatter("%(message)s"))
    llm_calls.setLevel(logging.INFO)
    _attach(llm_calls, calls_file)
    # the browser asks for /api/health every few seconds; keep those lines out of app.log
    logging.getLogger("uvicorn.access").addFilter(_quiet_polling)


def close_logging():
    while _handlers:
        logger, handler = _handlers.pop()
        logger.removeHandler(handler)
        handler.close()


def _attach(logger: logging.Logger, handler: logging.Handler):
    logger.addHandler(handler)
    _handlers.append((logger, handler))


def _quiet_polling(record: logging.LogRecord) -> bool:
    return "/api/health" not in record.getMessage()


def log_llm_call(task: str, attempt: int, model: str, seconds: float, finish: str, tokens: dict, outcome: str,
                 content: tuple[str, str, str] | None = None):
    """One line per LLM call. With `content` = (request, reply, detail) it is a block instead: header, the request (the user
    message; the fixed instructions are in config/prompts/<task>.md), the raw reply, and what the app made of it."""
    if not llm_calls.handlers:
        return
    header = f"===== {_now()}  {task}  attempt {attempt}  model {model}  {seconds:.1f} s  finish {finish or '?'}"
    if tokens:
        header += "  tokens " + " ".join(f"{name} {count}" for name, count in tokens.items())
    if content is None:
        llm_calls.info(f"{header}  result: {outcome}")
        return
    request, reply, detail = content
    try:
        shown = json.dumps(json.loads(reply), indent=1, ensure_ascii=False)
    except ValueError:
        shown = reply           # not JSON: show it exactly as it came
    llm_calls.info("\n".join([
        header,
        "----- request", request,
        "----- reply (raw)", shown,
        f"----- result: {detail}", ""]))


def _now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
