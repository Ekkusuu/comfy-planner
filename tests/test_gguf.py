"""GGUF header reader and one-slot KV-cache estimate: tiny synthetic files, no real model."""
import struct
from pathlib import Path

import pytest

from app.llm import gguf
from app.llm.gguf import GgufError, MAX_HEADER, MAX_KEPT, MAX_KEYS, file_bytes, read_metadata, slot_bytes


def _pack_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("<Q", len(b)) + b


def _pack_scalar(kind: int, value) -> bytes:
    return struct.pack("<I", kind) + struct.pack(gguf.SCALARS[kind], value)


def _pack_key(key: str, kind: int, payload: bytes) -> bytes:
    return _pack_str(key) + struct.pack("<I", kind) + payload


def write_gguf(path: Path, keys: list[bytes], tensor_count: int = 1):
    blob = b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", tensor_count) + struct.pack("<Q", len(keys))
    for k in keys:
        blob += k
    path.write_bytes(blob)


def scalar_key(key: str, kind: int, value) -> bytes:
    return _pack_key(key, kind, struct.pack(gguf.SCALARS[kind], value))


def string_key(key: str, value: str) -> bytes:
    return _pack_key(key, 8, _pack_str(value))


def array_u32_key(key: str, values: list[int]) -> bytes:
    return _pack_key(key, 9, struct.pack("<I", 4) + struct.pack("<Q", len(values)) + struct.pack(f"<{len(values)}I", *values))


def test_valid_tiny_header_reads_and_sizes_one_slot(tmp_path):
    p = tmp_path / "tiny.gguf"
    write_gguf(p, [
        string_key("general.architecture", "llama"),
        scalar_key("llama.block_count", 4, 2),
        scalar_key("llama.attention.head_count", 4, 8),
        scalar_key("llama.embedding_length", 4, 256),
    ])
    meta = read_metadata(p)
    assert meta["general.architecture"] == "llama"
    assert meta["llama.block_count"] == 2
    # 2 layers x 8 kv heads x (32*2 + 32*2) x ctx 512
    assert slot_bytes(meta, 512) == 2 * 8 * (32 * 2.0 + 32 * 2.0) * 512


def test_truncated_header_raises_gguf_error(tmp_path):
    p = tmp_path / "cut.gguf"
    p.write_bytes(b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", 1) + b"\x01")
    with pytest.raises(GgufError):
        read_metadata(p)
    p.write_bytes(b"not a gguf file at all")
    with pytest.raises(GgufError):
        read_metadata(p)


def test_oversized_counts_and_strings_are_bounded(tmp_path):
    p = tmp_path / "big-count.gguf"
    p.write_bytes(b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", 0) + struct.pack("<Q", MAX_KEYS + 1))
    with pytest.raises(GgufError):
        read_metadata(p)
    # a length past the header limit is refused without a huge allocation
    p2 = tmp_path / "big-str.gguf"
    blob = b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", 0) + struct.pack("<Q", 1)
    blob += _pack_str("x") + struct.pack("<I", 8) + struct.pack("<Q", MAX_HEADER + 1)
    p2.write_bytes(blob)
    with pytest.raises(GgufError):
        read_metadata(p2)
    # a string list with an unbelievable count is refused too
    p3 = tmp_path / "big-list.gguf"
    blob = b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", 0) + struct.pack("<Q", 1)
    blob += _pack_str("y") + struct.pack("<I", 9) + struct.pack("<I", 8) + struct.pack("<Q", MAX_HEADER)
    p3.write_bytes(blob)
    with pytest.raises(GgufError):
        read_metadata(p3)


def test_long_numeric_lists_are_capped_not_kept(tmp_path):
    p = tmp_path / "long.gguf"
    many = list(range(MAX_KEPT + 10))
    write_gguf(p, [
        string_key("general.architecture", "llama"),
        scalar_key("llama.block_count", 4, 1),
        scalar_key("llama.attention.head_count", 4, 4),
        scalar_key("llama.embedding_length", 4, 128),
        array_u32_key("llama.attention.head_count_kv", many),
    ])
    meta = read_metadata(p)
    # too long to keep: skipped, so the plain head count applies
    assert "llama.attention.head_count_kv" not in meta
    assert slot_bytes(meta, 64) == 64 * 4 * (32 * 2.0 + 32 * 2.0)


def test_sliding_window_uses_window_plus_batch():
    meta = {
        "general.architecture": "llama",
        "llama.block_count": 2,
        "llama.attention.head_count": 8,
        "llama.embedding_length": 256,
        "llama.attention.sliding_window": 1024,
        "llama.attention.sliding_window_pattern": [1, 1],
    }
    full = slot_bytes(meta, 8192, swa_full=True)
    windowed = slot_bytes(meta, 8192)
    cells = (1024 + gguf.UBATCH + 255) // 256 * 256
    assert cells < 8192
    assert windowed == 2 * 8 * (32 * 2.0 + 32 * 2.0) * cells
    assert full > windowed


def test_recurrent_layers_use_fixed_state_not_kv():
    base = {
        "general.architecture": "mamba",
        "mamba.block_count": 4,
        "mamba.attention.head_count": 8,
        "mamba.embedding_length": 256,
    }
    full = slot_bytes(base, 1024)
    hybrid = {
        **base,
        "mamba.full_attention_interval": 4,
        "mamba.ssm.state_size": 16,
        "mamba.ssm.inner_size": 64,
    }
    part = slot_bytes(hybrid, 1024)
    # three of four layers are recurrent with a tiny state: much smaller than full KV
    assert part < full
    assert part > 0


def test_missing_layer_info_raises(tmp_path):
    with pytest.raises(GgufError):
        slot_bytes({"general.architecture": "llama"}, 512)
    with pytest.raises(GgufError):
        slot_bytes({"general.architecture": "llama", "llama.block_count": 0,
                    "llama.attention.head_count": 8}, 512)


def test_file_bytes_sums_split_parts(tmp_path):
    a = tmp_path / "model-00001-of-00002.gguf"
    b = tmp_path / "model-00002-of-00002.gguf"
    a.write_bytes(b"x" * 10)
    b.write_bytes(b"y" * 7)
    assert file_bytes(a) == 17
    single = tmp_path / "solo.gguf"
    single.write_bytes(b"z" * 5)
    assert file_bytes(single) == 5
    with pytest.raises(GgufError):
        file_bytes(tmp_path / "missing.gguf")
