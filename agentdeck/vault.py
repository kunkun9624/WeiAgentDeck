"""Protected storage for provider secrets, independent of project workspaces."""

from __future__ import annotations

import base64
import ctypes
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

_KEYCHAIN = b"AGD-KEYCHAIN"
_SECRET_SERVICE = b"AGD-SECRET-SERVICE"
_PASSWORD_FILE = b"AGD-SCRYPT-AESGCM-1\0"


class VaultError(RuntimeError):
    """An actionable message without credential content."""


def _windows_protect(data: bytes, decrypt=False) -> bytes:
    from ctypes import byref, c_void_p, wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", c_void_p)]

    buffer = ctypes.create_string_buffer(data)
    source, target = Blob(len(data), ctypes.addressof(buffer)), Blob()
    crypt = ctypes.windll.crypt32
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not operation(byref(source), None, None, None, None, 1, byref(target)):
        raise VaultError("Windows 凭据保护失败，请确认登录的是原 Windows 帐户")
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(c_void_p(target.pbData))


def _keychain(data: bytes, decrypt: bool) -> bytes:
    """Keep the existing generic-password record. Never put its value in argv."""
    from ctypes import byref, c_uint32, c_void_p

    security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    service, account = b"com.agentdeck.credentials", str(os.getuid()).encode()
    item = c_void_p()
    size, existing = c_uint32(), c_void_p()
    args = (None, len(service), service, len(account), account)
    status = security.SecKeychainFindGenericPassword(
        *args, byref(size), byref(existing), byref(item)
    )
    try:
        if decrypt:
            if status:
                raise VaultError("无法读取 macOS 钥匙串，请解锁登录钥匙串")
            return base64.b64decode(ctypes.string_at(existing, size.value), validate=True)
        encoded = base64.b64encode(data)
        if status == -25300:  # errSecItemNotFound
            status = security.SecKeychainAddGenericPassword(*args, len(encoded), encoded, None)
        elif not status:
            status = security.SecKeychainItemModifyAttributesAndData(item, None, len(encoded), encoded)
        if status:
            raise VaultError("无法写入 macOS 钥匙串，请检查访问权限")
        return _KEYCHAIN
    finally:
        if existing:
            security.SecKeychainItemFreeContent(None, existing)
        if item:
            core.CFRelease(item)


def _native(data: bytes, decrypt=False) -> bytes:
    system = platform.system()
    if system == "Windows":
        return _windows_protect(data, decrypt)
    if system == "Darwin":
        return _keychain(data, decrypt)
    attributes = ["application", "agentdeck", "account", str(os.getuid())]
    operation = ["lookup"] if decrypt else ["store", "--label=AgentDeck credentials"]
    result = subprocess.run(
        ["secret-tool", *operation, *attributes],
        input=None if decrypt else base64.b64encode(data), capture_output=True, timeout=15,
        env={k: v for k, v in os.environ.items() if not k.startswith("AGENTDECK_")},
    )
    if result.returncode or (decrypt and not result.stdout):
        raise VaultError("无法访问 Linux Secret Service，请安装 secret-tool 并解锁桌面密钥环")
    if decrypt:
        return base64.b64decode(result.stdout.strip(), validate=True)
    return _SECRET_SERVICE


def _call_native(data: bytes, decrypt=False) -> bytes:
    try:
        return _native(data, decrypt)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise VaultError("系统密钥环不可用，请检查访问权限。Linux 需安装 secret-tool 并解锁密钥环") from None


def _password_box(data: bytes, password: str, *, decrypt=False) -> bytes:
    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ImportError:
        raise VaultError("主密码模式需要安装可选依赖，请在项目目录运行 python -m pip install \".[vault]\"") from None
    if not isinstance(password, str) or not 12 <= len(password) <= 1024:
        raise VaultError("请在启动前设置 12 至 1024 个字符的 AGENTDECK_MASTER_PASSWORD")
    if decrypt:
        raw = data[len(_PASSWORD_FILE):]
        salt, nonce, ciphertext = raw[:16], raw[16:28], raw[28:]
    else:
        salt, nonce = os.urandom(16), os.urandom(12)
    try:
        key = Scrypt(salt=salt, length=32, n=2**16, r=8, p=2).derive(password.encode())
        if decrypt:
            return AESGCM(key).decrypt(nonce, ciphertext, _PASSWORD_FILE)
        return _PASSWORD_FILE + salt + nonce + AESGCM(key).encrypt(nonce, data, _PASSWORD_FILE)
    except (InvalidTag, ValueError):
        raise VaultError("无法解密凭据，请核对启动时的主密码并确认文件未损坏") from None


def save(path: Path, values: dict[str, str], master_password: str | None = None):
    """Write atomically. A storage failure never falls back to plaintext."""
    path = Path(path)
    password = os.environ.get("AGENTDECK_MASTER_PASSWORD") if master_password is None else master_password
    payload = json.dumps(values, ensure_ascii=False, sort_keys=True).encode()
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.exists() and path.read_bytes().startswith(_PASSWORD_FILE) != (password is not None):
            raise VaultError("已有凭据使用不同的保存方式，请按原方式启动并移除旧凭据")
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                if password is not None:
                    stored = _password_box(payload, password)
                else:
                    stored = _call_native(payload)
                    if platform.system() not in ("Windows", "Darwin"):
                        stored = _SECRET_SERVICE
                if not values:
                    # An empty credential set no longer locks the user to one backend.
                    path.unlink(missing_ok=True)
                    return
                stream.write(stored)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                os.replace(tmp, path)
            finally:
                stream.close()
                tmp.unlink(missing_ok=True)
    except OSError:
        raise VaultError("凭据保存失败，请检查用户目录的磁盘空间和写入权限") from None


def load(path: Path, master_password: str | None = None) -> dict[str, str]:
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return {}
    except OSError:
        raise VaultError("无法打开凭据文件，请检查用户目录权限") from None
    password = os.environ.get("AGENTDECK_MASTER_PASSWORD") if master_password is None else master_password
    if raw.startswith(_PASSWORD_FILE):
        payload = _password_box(raw, password, decrypt=True)
    elif password is not None:
        raise VaultError("已有配置由系统密钥环保护，请取消 AGENTDECK_MASTER_PASSWORD 后重启")
    else:
        system = platform.system()
        if (system == "Darwin" and raw != _KEYCHAIN
                or system not in ("Windows", "Darwin") and raw != _SECRET_SERVICE):
            raise VaultError("凭据文件格式不正确，请检查是否来自另一台电脑")
        payload = _call_native(raw if system == "Windows" else b"", True)
    try:
        result = json.loads(payload)
        if not isinstance(result, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in result.items()):
            raise ValueError
        return result
    except (ValueError, RecursionError):
        raise VaultError("凭据内容损坏，请从备份恢复") from None
