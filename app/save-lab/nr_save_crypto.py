"""Minimal MIT-licensed Nightreign BND4 entry codec; no filesystem writes.

Copyright (c) 2026 Hapfel. Adapted for Nightreign Expedition Archive.
Source: er-save-manager commit bde1359ee47b6381b54fcd6bf6b7229b86cd483d.
See licenses/er-save-manager/LICENSE and SOURCE.json for provenance.
Only the existing PyCryptodome backend is required at runtime.
"""
from Crypto.Cipher import AES

_NR_KEY = bytes.fromhex('18f6326605bd178a5524523ac0a0c609')
_IV_SIZE = 16


def _decrypt_entry(raw: bytes, offset: int, size: int) -> bytearray:
    """Decrypt one IV-prefixed BND4 entry, retaining its checksum and padding."""
    enc = raw[offset:offset + size]
    iv = enc[:_IV_SIZE]
    payload = enc[_IV_SIZE:]
    return bytearray(AES.new(_NR_KEY, AES.MODE_CBC, iv).decrypt(payload))


def _encrypt_entry(iv: bytes, decrypted: bytearray) -> bytes:
    """In-memory inverse used by synthetic fixtures; never writes save files."""
    return iv + AES.new(_NR_KEY, AES.MODE_CBC, iv).encrypt(bytes(decrypted))
