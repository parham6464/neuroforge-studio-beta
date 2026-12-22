"""OS-backed credential vault.

Windows uses Credential Manager through advapi32 (DPAPI-protected, per-user).
Secrets are never written to SQLite or returned by the API. On non-Windows
platforms the optional keyring library is used when present; otherwise the
vault reports itself as unavailable instead of silently using plaintext.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Any

PREFIX = "NeuroForgeStudioBeta/provider/"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168

if sys.platform == "win32":
    from ctypes import wintypes

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class _CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", _FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _advapi32.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
    _advapi32.CredWriteW.restype = wintypes.BOOL
    _advapi32.CredReadW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)),
    ]
    _advapi32.CredReadW.restype = wintypes.BOOL
    _advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _advapi32.CredDeleteW.restype = wintypes.BOOL
    _advapi32.CredFree.argtypes = [ctypes.c_void_p]
    _advapi32.CredFree.restype = None


def _target(provider_id: str) -> str:
    clean = "".join(ch for ch in provider_id if ch.isalnum() or ch in "-_")
    if not clean:
        raise ValueError("provider_id is required")
    return f"{PREFIX}{clean}"


def status() -> dict[str, Any]:
    if sys.platform == "win32":
        return {
            "available": True,
            "backend": "Windows Credential Manager",
            "encrypted_at_rest": True,
            "detail": "Secrets are stored as per-user generic credentials protected by Windows DPAPI.",
        }
    try:
        import keyring  # type: ignore

        backend = keyring.get_keyring()
        name = type(backend).__name__
        available = "fail" not in name.lower()
        return {
            "available": available,
            "backend": f"keyring:{name}",
            "encrypted_at_rest": available,
            "detail": "Uses the platform keyring when a real backend is available." if available else "No secure keyring backend.",
        }
    except Exception:
        return {
            "available": False,
            "backend": "unavailable",
            "encrypted_at_rest": False,
            "detail": "Install a system keyring backend; Studio will not store keys in plaintext.",
        }


def set_secret(provider_id: str, secret: str) -> None:
    if not secret or not secret.strip():
        raise ValueError("secret must not be empty")
    if sys.platform == "win32":
        target = _target(provider_id)
        blob = secret.encode("utf-16-le")
        buffer = (ctypes.c_byte * len(blob)).from_buffer_copy(blob)
        # Keep every string buffer alive until CredWriteW returns.
        target_buf = ctypes.create_unicode_buffer(target)
        comment_buf = ctypes.create_unicode_buffer("NeuroForge Studio Beta provider credential")
        user_buf = ctypes.create_unicode_buffer("NeuroForge Studio Beta")
        cred = _CREDENTIALW()
        cred.Flags = 0
        cred.Type = CRED_TYPE_GENERIC
        cred.TargetName = ctypes.cast(target_buf, ctypes.c_wchar_p)
        cred.Comment = ctypes.cast(comment_buf, ctypes.c_wchar_p)
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))
        cred.Persist = CRED_PERSIST_LOCAL_MACHINE
        cred.AttributeCount = 0
        cred.Attributes = None
        cred.TargetAlias = None
        cred.UserName = ctypes.cast(user_buf, ctypes.c_wchar_p)
        ok = _advapi32.CredWriteW(ctypes.byref(cred), 0)
        if not ok:
            raise OSError(ctypes.get_last_error(), "CredWriteW failed")
        return
    import keyring  # type: ignore

    keyring.set_password("NeuroForge Studio Beta", _target(provider_id), secret)


def get_secret(provider_id: str) -> str | None:
    if sys.platform == "win32":
        target = _target(provider_id)
        pointer = ctypes.POINTER(_CREDENTIALW)()
        ok = _advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer))
        if not ok:
            error = ctypes.get_last_error()
            if error == ERROR_NOT_FOUND:
                return None
            raise OSError(error, "CredReadW failed")
        try:
            cred = pointer.contents
            size = int(cred.CredentialBlobSize)
            if size <= 0:
                return ""
            raw = ctypes.string_at(cred.CredentialBlob, size)
            return raw.decode("utf-16-le")
        finally:
            _advapi32.CredFree(pointer)
    try:
        import keyring  # type: ignore

        return keyring.get_password("NeuroForge Studio Beta", _target(provider_id))
    except Exception:
        return None


def delete_secret(provider_id: str) -> bool:
    if sys.platform == "win32":
        target = _target(provider_id)
        ok = _advapi32.CredDeleteW(target, CRED_TYPE_GENERIC, 0)
        if ok:
            return True
        error = ctypes.get_last_error()
        if error == ERROR_NOT_FOUND:
            return False
        raise OSError(error, "CredDeleteW failed")
    try:
        import keyring  # type: ignore

        keyring.delete_password("NeuroForge Studio Beta", _target(provider_id))
        return True
    except Exception:
        return False


def has_secret(provider_id: str) -> bool:
    try:
        return get_secret(provider_id) is not None
    except Exception:
        return False
