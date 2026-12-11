"""How much graphics memory is free, from nvidia-smi."""
import asyncio
import re
import shutil


async def free_vram() -> str:
    """Free GPU memory from nvidia-smi, for the log (so a leaked LLM process shows up). '?' if unavailable."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return "?"
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(exe, "--query-gpu=memory.free", "--format=csv,noheader",
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 10)
        return out.decode().strip() or "?"
    except (OSError, asyncio.TimeoutError):
        return "?"
    finally:
        if proc is not None and proc.returncode is None:   # timed out or cancelled: don't leave it running
            proc.kill()


async def free_vram_mib() -> int | None:
    """Free GPU memory in MiB, or None when it can't be measured. With several cards, the one with the least: llama.cpp spreads a model
    over them, so each must have room."""
    found = [int(n) for n in re.findall(r"(\d+)\s*MiB", await free_vram())]
    return min(found) if found else None
