"""Secrets: redaction, the encrypted store (no plain text on disk), DPAPI on Windows, and keys read from environment variables."""
import logging
import sys

import pytest

import app.llm.secrets as secrets_module
from app.llm.errors import LlmError
from app.llm.secrets import ENV_NAME, SecretError, SecretStore, redact, register_secret, user_env
from app.logs import RedactingFormatter
from tests.llm_fakes import fake_store

TOKEN = "tok_" + "Q7x9Zk2LmN4pR8sT"          # made up


def test_redact_blanks_headers_fields_and_key_shaped_words():
    text = ("Authorization: Bearer abc123SECRET456 | x-goog-api-key: AIzaSyA1234567890abcdefghijklmnopqrstu | "
            "body refresh_token=1//0gAAAAAAAAAAAAAAAAAAAAAAAA&grant_type=refresh_token | {\"access_token\": \"ya29.a0AfH6SMBxxxxxxxxxxxxxxxxxxxx\"} | "
            "sk-or-v1-abcdefghijklmnopqrstuvwxyz0123 | eyJhbGciOiJub25lIn0.eyJzdWIiOiIxMjMifQ.sig | code=AbCdEfGhIjKlMnOp&state=keep")
    out = redact(text)
    for secret in ("abc123SECRET456", "AIzaSyA1234567890", "1//0gAAAA", "ya29.a0AfH6", "sk-or-v1-abc", "eyJhbGciOiJub25lIn0", "AbCdEfGhIjKlMnOp"):
        assert secret not in out, secret
    assert "grant_type=refresh_token" in out and "state=keep" in out           # ordinary text stays


def test_redact_blanks_every_value_this_process_has_registered():
    register_secret(TOKEN)
    assert TOKEN not in redact(f"the provider said: invalid token {TOKEN}.")
    assert redact("plain words") == "plain words"


def test_llm_error_messages_are_redacted():
    register_secret(TOKEN)
    assert TOKEN not in LlmError("server", f"it echoed {TOKEN}").message


def test_logging_formatter_redacts_messages_and_tracebacks():
    fmt = RedactingFormatter("%(message)s")
    try:
        raise ValueError(f"Authorization: Bearer {TOKEN}")
    except ValueError:
        record = logging.LogRecord("llm", logging.WARNING, __file__, 1, "sent Authorization: Bearer %s", (TOKEN,), sys.exc_info())
    assert TOKEN not in fmt.format(record)


def test_store_writes_nothing_readable(tmp_path):
    store = fake_store(tmp_path)
    store.save("key-demo", {"api_key": TOKEN})
    raw = (tmp_path / "credentials" / "key-demo.bin").read_bytes()
    assert TOKEN.encode() not in raw and b"api_key" not in raw
    assert store.load("key-demo") == {"api_key": TOKEN} and store.exists("key-demo")
    store.delete("key-demo")
    assert store.load("key-demo") is None and not store.exists("key-demo")
    assert not list((tmp_path / "credentials").glob("*"))                      # no temp file is left behind


def test_store_refuses_odd_names_and_damaged_files(tmp_path):
    store = fake_store(tmp_path)
    for bad in ("../x", "A", "a/b", ""):
        with pytest.raises(SecretError):
            store.save(bad, {})
    store.save("good", {"a": 1})
    (tmp_path / "credentials" / "good.bin").write_bytes(b"garbage")
    with pytest.raises(SecretError):
        store.load("good")


def test_nothing_is_saved_without_dpapi(tmp_path, monkeypatch):
    """No plain-text fallback: when the protector can't work, no file appears."""
    class Broken:
        def protect(self, data):
            raise SecretError("no DPAPI")
    store = SecretStore(tmp_path / "credentials", Broken())
    with pytest.raises(SecretError):
        store.save("key-x", {"api_key": TOKEN})
    assert not (tmp_path / "credentials").exists() or not list((tmp_path / "credentials").glob("*"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_dpapi_round_trip_and_other_entropy_cannot_open_it(tmp_path, monkeypatch):
    store = SecretStore(tmp_path / "credentials")            # the real DPAPI
    data = {"api_key": TOKEN, "list": ["a", "é"]}
    store.save("key-real", data)
    raw = (tmp_path / "credentials" / "key-real.bin").read_bytes()
    assert TOKEN.encode() not in raw and b"api_key" not in raw
    assert store.load("key-real") == data
    from app.llm.secrets import Dpapi
    # a blob protected with other entropy is not opened by us
    plain = Dpapi()
    monkeypatch.setattr(secrets_module, "ENTROPY", b"someone else")
    foreign = plain.protect(b"x")
    monkeypatch.undo()
    with pytest.raises(SecretError):
        plain.unprotect(foreign)


def test_user_env_reads_only_valid_names(monkeypatch):
    monkeypatch.setenv("CP_TEST_KEY_ONE", "  value-12345678  ")
    assert user_env("CP_TEST_KEY_ONE") == "value-12345678"
    assert user_env("CP_TEST_KEY_UNSET_XYZ") is None
    assert user_env("bad name") is None and user_env("") is None
    assert ENV_NAME.match("OPENAI_API_KEY") and not ENV_NAME.match("1ABC")
