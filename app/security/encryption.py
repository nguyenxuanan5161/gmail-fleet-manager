"""Symmetric encryption and SecretManager abstraction for OAuth tokens.

Uses Fernet (AES-128-CBC + HMAC-SHA256) from `cryptography`.
In production, configure ENCRYPTION_KEY from a dedicated Secret Manager
(AWS Secrets Manager, GCP Secret Manager, HashiCorp Vault, etc.).
"""

import base64
import hashlib
from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


class SecretManager:
    """Encrypts and decrypts sensitive OAuth credentials before DB storage."""

    def __init__(self, key: str | None = None) -> None:
        raw_key = key if key is not None else get_settings().encryption_key
        self._fernet = Fernet(self._normalize_key(raw_key))

    @staticmethod
    def _normalize_key(raw_key: str) -> bytes:
        """Accept a valid Fernet key or derive a deterministic 32-byte key in dev."""
        if raw_key:
            key_bytes = raw_key.encode("utf-8")
            try:
                Fernet(key_bytes)
                return key_bytes
            except ValueError:
                digest = hashlib.sha256(key_bytes).digest()
                return base64.urlsafe_b64encode(digest)
        # Development fallback key (derived from default app secret; override in prod!)
        digest = hashlib.sha256(b"gmail-fleet-manager-dev-key-change-in-prod").digest()
        return base64.urlsafe_b64encode(digest)

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a plaintext secret into a URL-safe base64 token."""
        if not plaintext:
            return ""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a stored ciphertext back to plaintext."""
        if not ciphertext:
            return ""
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Failed to decrypt secret: invalid encryption key or corrupted token") from exc

    @staticmethod
    def mask(secret: str | None) -> str:
        """Return a safe masked representation for logs/UI."""
        if not secret:
            return "<empty>"
        if len(secret) <= 8:
            return "****"
        return f"{secret[:4]}...{secret[-4:]}"


_default_secret_manager: SecretManager | None = None


def get_secret_manager() -> SecretManager:
    """Return a singleton SecretManager initialized from app settings."""
    global _default_secret_manager
    if _default_secret_manager is None:
        _default_secret_manager = SecretManager()
    return _default_secret_manager
