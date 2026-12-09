"""Secrets: Windows DPAPI storage, user environment variables, and redaction for every log and answer.

Nothing secret is ever written as plain text. Sign-in tokens and API keys entered in the app go into files under
data/credentials/, each encrypted with the Windows Data Protection API (CryptProtectData: only this Windows user, on this
PC, can decrypt it). If DPAPI is not available (not Windows) nothing is saved: there is no plain-text fallback.

`redact(text)` blanks anything that looks like a secret (headers, token fields, key-shaped words) and every secret value this
process has read or saved. Log files, error messages and API answers go through it.
"""
import ctypes
import json
import os
import re
import sys
import threading
from ctypes import wintypes
from pathlib import Path

CRYPTPROTECT_UI_FORBIDDEN = 0x1
ENTROPY = b"comfy-planner/credentials/v1"      # other programs that call CryptUnprotectData without it can't open our files
MASK = "***"
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


class SecretError(Exception):
    """A secret couldn't be saved or read. The message is safe to show."""


# ---------- redaction ----------

_known: set[str] = set()
_known_lock = threading.Lock()


def register_secret(value) -> None:
    """Remember a secret value so redact() blanks it wherever it shows up. Only kept in memory."""
    if isinstance(value, str) and len(value) >= 8:
        with _known_lock:
            _known.add(value)


def register_all(data) -> None:
    """register_secret for every string inside a dict or list (a decrypted credential)."""
    if isinstance(data, dict):
        for v in data.values():
            register_all(v)
    elif isinstance(data, (list, tuple)):
        for v in data:
            register_all(v)
    else:
        register_secret(data)


_PATTERNS = [
    # Authorization: Bearer xxx   /   "authorization": "Bearer xxx"
    (re.compile(r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?(?:bearer|basic)\s+)[^\s\"',;]+"), r"\1" + MASK),
    # key headers and fields: x-goog-api-key: xxx, api_key=xxx, "x-api-key": "xxx"
    (re.compile(r"(?i)((?:x-goog-api-key|x-api-key|api[-_]?key|apikey|proxy-authorization|cookie)[\"']?\s*[:=]\s*[\"']?)[^\s\"',;&]+"), r"\1" + MASK),
    # JSON token fields
    (re.compile(r"(?i)([\"'](?:access_token|refresh_token|id_token|client_secret|code_verifier|password|token)[\"']\s*:\s*[\"'])[^\"']*"), r"\1" + MASK),
    # form / query fields
    (re.compile(r"(?i)\b((?:access_token|refresh_token|id_token|client_secret|code_verifier)=)[^&\s\"']+"), r"\1" + MASK),
    (re.compile(r"(?i)\b((?:code|key|token)=)[^&\s\"']{10,}"), r"\1" + MASK),
    # things shaped like tokens and keys
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"), MASK),     # JWT
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), MASK),                                       # OpenAI / OpenRouter / DeepSeek style keys
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), MASK),                                      # Google API keys
    (re.compile(r"\bya29\.[A-Za-z0-9._-]{20,}"), MASK),                                   # Google access tokens
    (re.compile(r"\b1//[A-Za-z0-9_-]{20,}"), MASK),                                       # Google refresh tokens
    (re.compile(r"\bGOCSPX-[A-Za-z0-9_-]{10,}"), MASK),                                   # Google client secrets
]


def redact(text) -> str:
    """`text` with secrets blanked out (see the module docstring). Anything that isn't text is turned into text first."""
    if not isinstance(text, str):
        text = str(text)
    with _known_lock:
        known = sorted(_known, key=len, reverse=True)
    for value in known:
        if value in text:
            text = text.replace(value, MASK)
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


# ---------- user environment variables ----------

def user_env(name: str) -> str | None:
    """The value of an environment variable: the process's own, else (Windows) the user-level value in HKCU\\Environment, so a key set
    with the Windows 'Edit environment variables' dialog works without restarting the app. None if unset or empty."""
    if not ENV_NAME.match(name or ""):
        return None
    value = os.environ.get(name)
    if not value and sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value = winreg.QueryValueEx(key, name)[0]
        except OSError:
            value = None
    value = value.strip() if isinstance(value, str) else ""
    if value:
        register_secret(value)
    return value or None


# ---------- DPAPI ----------

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


class Dpapi:
    """Windows Data Protection API for the current user. protect(bytes) -> bytes, unprotect(bytes) -> bytes."""

    def __init__(self):
        if sys.platform != "win32":
            raise SecretError("Saving sign-ins and keys needs Windows (the Data Protection API). Nothing was saved.")
        self._crypt = ctypes.WinDLL("crypt32", use_last_error=True)
        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        blob = ctypes.POINTER(_Blob)
        self._crypt.CryptProtectData.argtypes = [blob, wintypes.LPCWSTR, blob, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, blob]
        self._crypt.CryptProtectData.restype = wintypes.BOOL
        self._crypt.CryptUnprotectData.argtypes = [blob, ctypes.POINTER(wintypes.LPWSTR), blob, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, blob]
        self._crypt.CryptUnprotectData.restype = wintypes.BOOL
        self._kernel.LocalFree.argtypes = [ctypes.c_void_p]
        self._kernel.LocalFree.restype = ctypes.c_void_p

    @staticmethod
    def _in(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _take(self, out: _Blob) -> bytes:
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            self._kernel.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))

    def protect(self, data: bytes) -> bytes:
        src, keep1 = self._in(data)
        ent, keep2 = self._in(ENTROPY)
        out = _Blob()
        if not self._crypt.CryptProtectData(ctypes.byref(src), "Comfy Planner", ctypes.byref(ent), None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
            raise SecretError(f"Windows couldn't encrypt the secret (error {ctypes.get_last_error()}). Nothing was saved.")
        return self._take(out)

    def unprotect(self, data: bytes) -> bytes:
        src, keep1 = self._in(data)
        ent, keep2 = self._in(ENTROPY)
        out = _Blob()
        if not self._crypt.CryptUnprotectData(ctypes.byref(src), None, ctypes.byref(ent), None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
            raise SecretError("The saved secret can't be opened by this Windows account (it was saved by another user or PC, or the file is damaged).")
        return self._take(out)


class SecretStore:
    """Encrypted files in one folder, one per name ("key-<profile>", "login-<provider>"). Holds a JSON object each.
    `protector` is DPAPI; tests pass a stand-in with protect/unprotect."""

    def __init__(self, folder: Path, protector=None):
        self.folder = Path(folder)
        self._protector = protector

    @property
    def protector(self):
        if self._protector is None:
            self._protector = Dpapi()
        return self._protector

    def _path(self, name: str) -> Path:
        if not NAME.match(name):
            raise SecretError("Invalid secret name.")
        return self.folder / f"{name}.bin"

    def exists(self, name: str) -> bool:
        return self._path(name).is_file()

    def save(self, name: str, data: dict) -> None:
        path = self._path(name)
        register_all(data)
        blob = self.protector.protect(json.dumps(data).encode("utf-8"))      # encrypted before any file is touched
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        try:
            tmp.write_bytes(blob)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def load(self, name: str) -> dict | None:
        """The saved object, or None when nothing is saved. SecretError when the file can't be decrypted."""
        path = self._path(name)
        if not path.is_file():
            return None
        try:
            data = json.loads(self.protector.unprotect(path.read_bytes()).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            raise SecretError("The saved secret is damaged.") from e
        register_all(data)
        return data

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)
