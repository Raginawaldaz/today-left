"""密码哈希、数据密钥封装与保险库加解密。"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SALT_BYTES = 16
DEK_BYTES = 32
NONCE_BYTES = 12
VAULT_MAGIC = b"TLVT"
VAULT_VERSION = 1
VAULT_HEADER_BYTES = len(VAULT_MAGIC) + 1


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


def _scrypt(password: str, salt: bytes, params: dict[str, int | str] | None = None) -> bytes:
    cfg = params or kdf_params()
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=int(cfg["n"]),
        r=int(cfg["r"]),
        p=int(cfg["p"]),
        dklen=int(cfg["dklen"]),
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


def derive_wrap_key(
    password: str,
    wrap_salt: bytes,
    params: dict[str, int | str] | None = None,
) -> bytes:
    return _scrypt(password, wrap_salt, params)


def wrap_dek(wrap_key: bytes, dek: bytes) -> bytes:
    nonce = secrets.token_bytes(NONCE_BYTES)
    packed = nonce + AESGCM(wrap_key).encrypt(nonce, dek, None)
    return packed


def unwrap_dek(wrap_key: bytes, wrapped: bytes) -> bytes:
    if len(wrapped) <= NONCE_BYTES:
        raise CryptoError("封装数据无效")
    nonce = wrapped[:NONCE_BYTES]
    payload = wrapped[NONCE_BYTES:]
    try:
        return AESGCM(wrap_key).decrypt(nonce, payload, None)
    except InvalidTag as exc:
        raise CryptoError("无法解开数据密钥") from exc


def encrypt_bytes(dek: bytes, plaintext: bytes) -> bytes:
    nonce = secrets.token_bytes(NONCE_BYTES)
    ciphertext = AESGCM(dek).encrypt(nonce, plaintext, None)
    return VAULT_MAGIC + bytes([VAULT_VERSION]) + nonce + ciphertext


def decrypt_bytes(dek: bytes, vault: bytes) -> bytes:
    if len(vault) < VAULT_HEADER_BYTES + NONCE_BYTES + 16:
        raise CryptoError("保险库损坏")
    if vault[: len(VAULT_MAGIC)] != VAULT_MAGIC:
        raise CryptoError("保险库格式无效")
    version = vault[len(VAULT_MAGIC)]
    if version != VAULT_VERSION:
        raise CryptoError("保险库版本不受支持")
    nonce_start = VAULT_HEADER_BYTES
    nonce = vault[nonce_start : nonce_start + NONCE_BYTES]
    ciphertext = vault[nonce_start + NONCE_BYTES :]
    try:
        return AESGCM(dek).decrypt(nonce, ciphertext, None)
    except InvalidTag as exc:
        raise CryptoError("无法解密保险库") from exc


def wipe_bytes(buf: bytearray) -> None:
    for index in range(len(buf)):
        buf[index] = 0
