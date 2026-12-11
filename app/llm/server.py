"""Start and stop llama.cpp's `llama-server` (OpenAI-compatible API). One model is loaded at a time."""
import asyncio
import logging
import re
import subprocess
import sys

import httpx

from app import vram
from app.config import Config
from app.llm import gguf

log = logging.getLogger("llm")

# Parallel planning (Settings): several slots, so several jobs are planned at once. Each slot adds a KV cache, and the card must keep
# this much free next to the model and the caches: Windows would otherwise move the overflow to shared memory, which is far slower
# than planning one job at a time.
MARGIN_MIB = 1536
RUNTIME_MIB = 384       # llama-server's own use beyond the model and the caches (compute buffers, the CUDA context), as measured
NO_MEMORY = "not enough graphics memory"
UNMEASURED = "graphics memory can't be measured"
UNREADABLE = "the model file doesn't say how much memory it needs"
OWN_OPTIONS = "the extra options set the slots or the context size"
SLOT_FLAGS = ("-np", "--parallel", "-c", "--ctx-size")     # set by the user themselves: the app then leaves the slots alone
SETTLE_SECONDS = 1.0        # ComfyUI unloads its models a moment after being asked to
SETTLE_READS = 6


class LlmServerError(Exception):
    """llama-server didn't start, or didn't stop."""


# Memory flags, added when the llama-server build knows them (older builds refuse unknown flags).
# Recent builds keep a cache of earlier prompts in system RAM (--cache-ram, 8 GiB by default; about 1 GiB per long prompt)
# and context checkpoints per slot. The planner never sends the same long prompt again after other ones, and retries reuse
# the slot's own context, so both caches only cost memory: measured on a 12B model, 17.7 GB of RAM fell to 8.9 GB with them
# off, at the same speed.
MEMORY_FLAGS = (("--cache-ram", "0"), ("--ctx-checkpoints", "0"))
# Speed flag, added the same way. N-gram speculative decoding needs no second model: it proposes the next tokens by looking for
# the text just written earlier in the prompt (the wildcard entries and tags the writer copies into its answer) and the model
# checks them in one step. Measured on a 12B model with a real write_prompts request: 10.3-12.8 s -> 7.2-8.2 s, with the same
# kind of replies. (Flash attention is already on: this build's --flash-attn defaults to auto, and forcing it on measured the same.)
SPEED_FLAGS = (("--spec-type", "ngram-simple"),)

_help_text: dict[tuple[str, float], str] = {}       # llama-server --help output by (binary, modified time)


async def help_text(binary) -> str:
    """The binary's --help output ('' if it cannot be read). Asked once per binary file."""
    try:
        key = (str(binary), binary.stat().st_mtime)
    except OSError:
        return ""
    if key not in _help_text:
        kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        try:
            proc = await asyncio.create_subprocess_exec(str(binary), "--help", stdin=asyncio.subprocess.DEVNULL,
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, **kwargs)
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                out = b""
        except OSError:
            out = b""
        _help_text[key] = out.decode("utf-8", "replace")
    return _help_text[key]


def _listed_flags(wanted, help_output: str, extra_args: list[str]) -> list[str]:
    """The (flag, value) pairs that this build lists in its help, minus any the user already sets in the extra arguments."""
    flags = []
    for name, value in wanted:
        if re.search(rf"(^|[\s,]){re.escape(name)}([\s,=]|$)", help_output, re.M) and not any(a == name or a.startswith(f"{name}=") for a in extra_args):
            flags += [name, value]
    return flags


def memory_flags(help_output: str, extra_args: list[str]) -> list[str]:
    """MEMORY_FLAGS that this build lists in its help, minus any the user already sets in the extra arguments."""
    return _listed_flags(MEMORY_FLAGS, help_output, extra_args)


def speed_flags(help_output: str, extra_args: list[str]) -> list[str]:
    """SPEED_FLAGS that this build lists in its help, minus any the user already sets in the extra arguments."""
    return _listed_flags(SPEED_FLAGS, help_output, extra_args)


def option(extra_args: list[str], names: tuple[str, ...], default: str) -> str:
    """The value the extra arguments give one of these flags ("--flag value" or "--flag=value"), the last one winning."""
    value = default
    for i, arg in enumerate(extra_args):
        name, equals, given = arg.partition("=")
        if name in names:
            value = given if equals else (extra_args[i + 1] if i + 1 < len(extra_args) else default)
    return value


def fit_slots(wanted: int, free_mib: int, model_mib: int, slot_mib: int) -> int:
    """The most slots, up to `wanted`, whose caches fit on the card next to the model with MARGIN_MIB left over once it runs; 1 when not even two do."""
    return next((n for n in range(wanted, 1, -1) if free_mib >= model_mib + n * slot_mib + RUNTIME_MIB + MARGIN_MIB), 1)


class LlamaServer:
    def __init__(self, config: Config):
        self.config = config
        self.proc: asyncio.subprocess.Process | None = None
        self.memory_flags: list[str] = []          # set by start() from the binary's --help
        self.speed_flags: list[str] = []
        self._launched: list[str] | None = None    # the command line of the running process
        self.slots = 1                  # requests the running process answers at once (--parallel)
        self.one_at_a_time = ""         # why it has one slot although parallel planning is on
        self._wanted = 1                # how many were wanted when it was started

    @property
    def url(self) -> str:
        return self.config.llm_url

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    def command(self) -> list[str]:
        c = self.config
        # one slot unless parallel planning wants more: the app then makes one call at a time, and every extra slot costs VRAM.
        # The context is split over the slots, so the total grows with them and each keeps `ctx_size`.
        return [str(c.llm_binary), "--model", str(c.llm_model_path), "--host", c.llm_host, "--port", str(c.llm_port),
                "--ctx-size", str(c.llm_ctx_size * self.slots), "--n-gpu-layers", str(c.llm_gpu_layers), "--jinja",
                "--parallel", str(self.slots), *self.memory_flags, *self.speed_flags, *c.llm_extra_args]

    @property
    def wanted_slots(self) -> int:
        c = self.config
        return c.planning_parallel_max if c.planning_parallel else 1

    # ---------- start ----------

    async def start(self):
        """Launch the server and wait until /health says the model is loaded. One that is already running (kept loaded
        between plans) is reused unless the settings behind its command line, or the slots wanted, have changed since.

        With parallel planning on it gets as many slots as the card has room for. The free memory is checked again once the model is
        loaded, and a server that left less than the margin free is started again with one slot."""
        wanted = self.wanted_slots
        if self.running:
            if self.command() == self._launched and wanted == self._wanted:
                return
            log.info("the LLM settings changed; restarting llama-server")
            await self.stop()
        c = self.config
        if not c.llm_binary.is_file():
            # a path goes on a line of its own: the Plan page shows it apart from the sentence
            raise LlmServerError(f"llama-server not found. Set its path in Settings, under Advanced model settings.\n{c.llm_binary}")
        try:
            model = c.llm_model_path
        except KeyError as e:
            raise LlmServerError(e.args[0]) from e
        if not model.is_file():
            raise LlmServerError(f"LLM model file not found. Choose a model in Settings.\n{model}")
        if await self._answers():
            raise LlmServerError(f"Something is already answering on {self.url} (a leftover llama-server?). Stop it first.")
        help_output = await help_text(c.llm_binary)
        self.memory_flags = memory_flags(help_output, c.llm_extra_args)
        self.speed_flags = speed_flags(help_output, c.llm_extra_args)
        added = [*self.memory_flags, *self.speed_flags]
        slots, why = await self._room_for(wanted, model) if wanted > 1 else (1, "")
        if slots > 1:
            try:
                await self._launch(model, slots, added)
            except LlmServerError as e:
                log.warning("llama-server did not start with %d slots: %s", slots, e)
                slots, why = 1, NO_MEMORY
            else:
                free = await vram.free_vram_mib()
                if free is None or free < MARGIN_MIB:
                    log.warning("only %s MiB of graphics memory left with %d slots; starting llama-server again with one", "?" if free is None else free, slots)
                    await self.stop()
                    slots, why = 1, NO_MEMORY
        if slots == 1:
            await self._launch(model, 1, added)
        self.one_at_a_time, self._wanted = why, wanted

    async def _launch(self, model, slots: int, added: list[str]):
        self.slots = slots
        log.info("starting llama-server with %s%s%s", model.name, f", {slots} slots" if slots > 1 else "", f" ({' '.join(added)})" if added else "")
        kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        self._launched = self.command()
        self.proc = await asyncio.create_subprocess_exec(*self._launched, stdin=asyncio.subprocess.DEVNULL,
                                                         stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, **kwargs)
        try:
            await self._wait_ready()
        except BaseException:
            await self.stop()
            raise

    async def _room_for(self, wanted: int, model) -> tuple[int, str]:
        """(how many slots the card has room for, why only one), estimated before the model is loaded: the GPU lease has had ComfyUI
        unload its models, so what is free now is what llama-server gets."""
        c = self.config
        extra = c.llm_extra_args
        if any(arg.partition("=")[0] in SLOT_FLAGS for arg in extra):
            return 1, OWN_OPTIONS
        try:
            meta = await asyncio.to_thread(gguf.read_metadata, model)
            slot = gguf.slot_bytes(meta, c.llm_ctx_size, option(extra, ("-ctk", "--cache-type-k"), "f16"),
                                   option(extra, ("-ctv", "--cache-type-v"), "f16"), "--swa-full" in extra)
            slot_mib, model_mib = -(-slot // 2**20), -(-gguf.file_bytes(model) // 2**20)
        except (gguf.GgufError, TypeError, ValueError, ZeroDivisionError) as e:      # a header with values of an unexpected type
            log.warning("parallel planning is off for this model: %s", e)
            return 1, UNREADABLE
        free = await vram.free_vram_mib()
        for _ in range(SETTLE_READS):       # ComfyUI may still be unloading: wait while the free memory grows
            if free is None or fit_slots(wanted, free, model_mib, slot_mib) == wanted:
                break
            await asyncio.sleep(SETTLE_SECONDS)
            before, free = free, await vram.free_vram_mib()
            if free is not None and free <= before:
                break
        if free is None:
            return 1, UNMEASURED
        slots = fit_slots(wanted, free, model_mib, slot_mib)
        log.info("parallel planning: %d MiB free, the model takes %d MiB and each slot %d MiB: %d of %d slots", free, model_mib, slot_mib, slots, wanted)
        return slots, "" if slots > 1 else NO_MEMORY

    async def _answers(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2) as http:
                return (await http.get(f"{self.url}/health")).status_code == 200
        except httpx.HTTPError:
            return False

    async def _wait_ready(self):
        deadline = asyncio.get_running_loop().time() + self.config.llm_start_timeout
        while asyncio.get_running_loop().time() < deadline:
            if self.proc.returncode is not None:
                raise LlmServerError(f"llama-server exited while loading the model (exit code {self.proc.returncode}).")
            if await self._answers():
                return
            await asyncio.sleep(0.5)
        raise LlmServerError(f"llama-server didn't become ready within {self.config.llm_start_timeout:.0f} seconds. "
                             "The GPU is probably out of memory: close games or other GPU-heavy programs, "
                             "or lower the context size in Settings.")

    # ---------- stop ----------

    async def stop(self):
        """Ask it to stop, kill it after stop_timeout, and confirm the process is gone."""
        proc, self.proc = self.proc, None
        if proc is None or proc.returncode is not None:
            return
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), self.config.llm_stop_timeout)
        except asyncio.TimeoutError:
            log.warning("llama-server ignored the stop request; killing it")
            proc.kill()
            try:
                await asyncio.wait_for(proc.wait(), 10)
            except asyncio.TimeoutError as e:
                raise LlmServerError("llama-server did not exit after being killed.") from e
