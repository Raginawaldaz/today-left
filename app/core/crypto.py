"""密码哈希、数据密钥封装与保险库加解密。"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SCRYPT_N = 65536
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
LEGACY_SCRYPT_N = 16384
USERNAME_SCRYPT_N = 16384
USERNAME_SCRYPT_R = 8
USERNAME_SCRYPT_P = 1
USERNAME_SCRYPT_DKLEN = 32
SCRYPT_MAXMEM_FLOOR = 128 * 1024 * 1024
SALT_BYTES = 16
DEK_BYTES = 32
NONCE_BYTES = 12
VAULT_MAGIC = b"TLVT"
VAULT_VERSION_LEGACY = 1
VAULT_VERSION = 2
VAULT_HEADER_BYTES = len(VAULT_MAGIC) + 1
WRAP_DEK_VERSION_LEGACY = 1
WRAP_DEK_VERSION = 2
WRAP_PURPOSE = b"TLWD"


class CryptoError(Exception):
    """加解密或校验失败。"""


def new_salt() -> bytes:
    return secrets.token_bytes(SALT_BYTES)


def new_dek() -> bytes:
    return secrets.token_bytes(DEK_BYTES)


def kdf_params() -> dict[str, int | str]:
    return {
        "name": "scrypt",
        "n": SCRYPT_N,
        "r": SCRYPT_R,
        "p": SCRYPT_P,
        "dklen": SCRYPT_DKLEN,
    }


def username_kdf_params() -> dict[str, int | str]:
    return {
        "name": "scrypt",
        "n": USERNAME_SCRYPT_N,
        "r": USERNAME_SCRYPT_R,
        "p": USERNAME_SCRYPT_P,
        "dklen": USERNAME_SCRYPT_DKLEN,
    }


def scrypt_maxmem(n: int, r: int) -> int:
    """返回 hashlib.scrypt 所需的 maxmem，避免触发默认 32 MiB 上限。"""
    return max(SCRYPT_MAXMEM_FLOOR, 128 * n * r * 2)


def _scrypt(password: str, salt: bytes, params: dict[str, int | str] | None = None) -> bytes:
    cfg = params or kdf_params()
    n = int(cfg["n"])
    r = int(cfg["r"])
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=int(cfg["p"]),
        dklen=int(cfg["dklen"]),
        maxmem=scrypt_maxmem(n, r),
    )


def hash_password(
    password: str,
    salt: bytes,
    params: dict[str, int | str] | None = None,
) -> bytes:
    return _scrypt(password, salt, params)


def verify_password(
    password: str,
    salt: bytes,
    expected_hash: bytes,
    params: dict[str, int | str] | None = None,
) -> bool:
    actual = hash_password(password, salt, params)
    return hmac.compare_digest(actual, expected_hash)


def hash_username(
    username_key: str,
    salt: bytes,
    params: dict[str, int | str] | None = None,
) -> bytes:
    return _scrypt(username_key, salt, params or username_kdf_params())


def derive_wrap_key(
    password: str,
    wrap_salt: bytes,
    params: dict[str, int | str] | None = None,
) -> bytes:
    return _scrypt(password, wrap_salt, params)


def vault_associated_data(account_id: str, version: int = VAULT_VERSION) -> bytes:
    return VAULT_MAGIC + bytes([version]) + b"|" + account_id.encode("utf-8")


def wrap_associated_data(account_id: str, version: int = WRAP_DEK_VERSION) -> bytes:
    return WRAP_PURPOSE + bytes([version]) + b"|" + account_id.encode("utf-8")


def wrap_dek(wrap_key: bytes, dek: bytes, associated_data: bytes | None = None) -> bytes:
    nonce = secrets.token_bytes(NONCE_BYTES)
    packed = nonce + AESGCM(wrap_key).encrypt(nonce, dek, associated_data)
    return packed


def unwrap_dek(
    wrap_key: bytes,
    wrapped: bytes,
    associated_data: bytes | None = None,
) -> bytes:
    if len(wrapped) <= NONCE_BYTES:
        raise CryptoError("封装数据无效")
    nonce = wrapped[:NONCE_BYTES]
    payload = wrapped[NONCE_BYTES:]
    try:
        return AESGCM(wrap_key).decrypt(nonce, payload, associated_data)
    except InvalidTag as exc:
        raise CryptoError("无法解开数据密钥") from exc


def encrypt_bytes(dek: bytes, plaintext: bytes, account_id: str) -> bytes:
    nonce = secrets.token_bytes(NONCE_BYTES)
    associated_data = vault_associated_data(account_id, VAULT_VERSION)
    ciphertext = AESGCM(dek).encrypt(nonce, plaintext, associated_data)
    return VAULT_MAGIC + bytes([VAULT_VERSION]) + nonce + ciphertext


def decrypt_bytes(dek: bytes, vault: bytes, account_id: str) -> bytes:
    if len(vault) < VAULT_HEADER_BYTES + NONCE_BYTES + 16:
        raise CryptoError("保险库损坏")
    if vault[: len(VAULT_MAGIC)] != VAULT_MAGIC:
        raise CryptoError("保险库格式无效")
    version = vault[len(VAULT_MAGIC)]
    if version not in (VAULT_VERSION_LEGACY, VAULT_VERSION):
        raise CryptoError("保险库版本不受支持")
    nonce_start = VAULT_HEADER_BYTES
    nonce = vault[nonce_start : nonce_start + NONCE_BYTES]
    ciphertext = vault[nonce_start + NONCE_BYTES :]
    associated_data = None
    if version != VAULT_VERSION_LEGACY:
        associated_data = vault_associated_data(account_id, version)
    try:
        return AESGCM(dek).decrypt(nonce, ciphertext, associated_data)
    except InvalidTag as exc:
        raise CryptoError("无法解密保险库") from exc


def wipe_bytes(buf: bytearray) -> None:
    for index in range(len(buf)):
        buf[index] = 0
