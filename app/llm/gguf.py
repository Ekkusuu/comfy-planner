"""What the app reads from a GGUF model file to size llama-server's memory: the weights' size on disk, and how much one slot's KV cache
(the context it holds while answering) takes. Only the key-value header is read, never the weights, and nothing is written.

The estimate follows llama.cpp, per layer: cells x KV heads x (key length x bytes of a K element + value length x bytes of a V element).
`cells` is the slot's context, or only the window plus one batch for a sliding-window layer. Hybrid models keep a small recurrent state
instead of a KV cache on most layers. Where the file does not say enough, the larger number is assumed."""
import re
import struct
from pathlib import Path

MAX_KEYS = 10_000
MAX_HEADER = 512 * 1024 * 1024      # the vocabulary makes headers tens of MB; refuse anything absurd
MAX_KEPT = 4096                     # longest numeric list that is kept (one entry per layer)
UBATCH = 512                        # llama-server's default physical batch: a sliding-window cache holds the window and one batch
SCALARS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}      # GGUF value types
STRING, ARRAY = 8, 9
CACHE_BYTES = {"f32": 4.0, "f16": 2.0, "bf16": 2.0, "q8_0": 34 / 32, "q4_0": 18 / 32, "q4_1": 20 / 32, "iq4_nl": 18 / 32,
               "q5_0": 22 / 32, "q5_1": 24 / 32}      # bytes per element of the cache types llama-server accepts


class GgufError(Exception):
    """Not a readable GGUF file, or one that does not say what the estimate needs."""


def read_metadata(path: Path) -> dict:
    """{key: number, text or list of numbers} of the file's header. The tokenizer (the bulk of it) and lists of text are skipped."""
    try:
        with Path(path).open("rb") as f:
            return _read(f)
    except (OSError, ValueError, struct.error, OverflowError) as e:
        raise GgufError(f"Could not read {Path(path).name}: {e}") from e


def _read(f) -> dict:
    def take(n: int) -> bytes:
        if not 0 <= n <= MAX_HEADER:
            raise ValueError("a length in the header is not believable")
        data = f.read(n)
        if len(data) != n:
            raise ValueError("the header ends too early")
        return data

    def number(fmt: str):
        return struct.unpack(fmt, take(struct.calcsize(fmt)))[0]

    def skip(n: int):
        if not 0 <= n <= MAX_HEADER or f.tell() + n > MAX_HEADER:
            raise ValueError("the header is too large")
        f.seek(n, 1)

    if take(4) != b"GGUF" or number("<I") < 2:
        raise ValueError("not a GGUF file")
    number("<Q")        # how many tensors
    count = number("<Q")
    if count > MAX_KEYS:
        raise ValueError("too many keys")
    out: dict = {}
    for _ in range(count):
        key = take(number("<Q")).decode("utf-8", "replace")
        kind = number("<I")
        wanted = not key.startswith("tokenizer.")
        if kind in SCALARS:
            out[key] = number(SCALARS[kind])
        elif kind == STRING:
            length = number("<Q")
            if wanted and length <= MAX_KEPT:
                out[key] = take(length).decode("utf-8", "replace")
            else:
                skip(length)
        elif kind == ARRAY:
            item, n = number("<I"), number("<Q")
            if item == STRING:
                if n > MAX_HEADER // 8:
                    raise ValueError("a list in the header is not believable")
                for _ in range(n):
                    skip(number("<Q"))
            elif item in SCALARS:
                size = struct.calcsize(SCALARS[item])
                if wanted and n <= MAX_KEPT:
                    out[key] = [v for (v,) in struct.iter_unpack(SCALARS[item], take(n * size))]
                else:
                    skip(n * size)
            else:
                raise ValueError("a list in the header has an unknown type")
        else:
            raise ValueError("a value in the header has an unknown type")
        if f.tell() > MAX_HEADER:
            raise ValueError("the header is too large")
    return out


def file_bytes(path: Path) -> int:
    """The model's size on disk: all the parts of a split model (name-00001-of-00003.gguf)."""
    path = Path(path)
    split = re.fullmatch(r"(.*)-\d{5}-of-(\d{5})\.gguf", path.name)
    parts = [path.with_name(f"{split[1]}-{n:05d}-of-{split[2]}.gguf") for n in range(1, int(split[2]) + 1)] if split else [path]
    try:
        return sum(p.stat().st_size for p in parts)
    except OSError as e:
        raise GgufError(f"Could not read the size of {path.name}: {e}") from e


def slot_bytes(meta: dict, ctx: int, type_k: str = "f16", type_v: str = "f16", swa_full: bool = False) -> int:
    """Bytes of GPU memory one more llama-server slot with a context of `ctx` tokens takes."""
    arch = meta.get("general.architecture")
    get = lambda key: meta.get(f"{arch}.{key}")
    layers, heads = get("block_count"), get("attention.head_count")
    if not isinstance(layers, int) or not 0 < layers <= MAX_KEPT or heads is None:
        raise GgufError("The model file does not say how many layers and heads it has.")

    def of(value, layer: int):
        """A setting that is one number for the whole model, or one per layer."""
        return (value[layer] if layer < len(value) else max(value, default=0)) if isinstance(value, list) else value

    width = get("embedding_length")
    window, pattern = get("attention.sliding_window"), get("attention.sliding_window_pattern")
    interval, state = get("full_attention_interval"), get("ssm.state_size")
    hybrid = isinstance(interval, int) and interval > 1 and bool(state)
    bytes_k, bytes_v = CACHE_BYTES.get(type_k, 4.0), CACHE_BYTES.get(type_v, 4.0)
    total = 0.0
    for layer in range(layers):
        if hybrid and (layer + 1) % interval:      # a recurrent layer: a state of fixed size, in 32-bit numbers
            ranks = max(get("ssm.time_step_rank") or 0, get("ssm.group_count") or 0, 1)
            total += 4 * (state * state * ranks + (get("ssm.inner_size") or width or 0) * (get("ssm.conv_kernel") or 4))
            continue
        head = of(heads, layer)
        head_kv = of(get("attention.head_count_kv"), layer) or head
        sliding = isinstance(pattern, list) and bool(of(pattern, layer))
        per_head = width // head if width and head else 0
        key_length = (sliding and get("attention.key_length_swa")) or get("attention.key_length") or per_head
        value_length = (sliding and get("attention.value_length_swa")) or get("attention.value_length") or per_head
        if not head_kv or not key_length or not value_length:
            raise GgufError("The model file does not say how big its heads are.")
        cells = ctx
        if sliding and isinstance(window, int) and window > 0 and not swa_full:
            cells = min(ctx, (window + UBATCH + 255) // 256 * 256)
        total += cells * head_kv * (key_length * bytes_k + value_length * bytes_v)
    return int(total)
