import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select

from app.core.redaction import KEYS
from app.engine.contracts import Problem
from app.models import VaultEntry


class Vault:
    def __init__(self, settings):
        try:
            raw = settings.vault_keys.get_secret_value() if settings.vault_keys else "{}"
            self.keys = {
                key: AESGCM(bytes.fromhex(value))
                for key, value in json.loads(raw or "{}").items()
                if isinstance(value, str) and len(value) == 64
            }
        except (ValueError, AttributeError, TypeError):
            self.keys = {}
        self.primary = settings.vault_primary_key

    @property
    def available(self):
        return self.primary in self.keys

    @staticmethod
    def context(entry):
        return f"flowforge/v1/{entry.workspace_id}/{entry.id}/{entry.alias}/{entry.kind}/{entry.revision}".encode()

    def seal(self, entry, data):
        if not self.available:
            raise Problem("vault_unavailable", "An active vault encryption key must be configured.")
        nonce = os.urandom(12)
        entry.key_id = self.primary
        entry.sealed = nonce + self.keys[self.primary].encrypt(
            nonce,
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(),
            self.context(entry),
        )

    def open(self, entry):
        try:
            key = self.keys[entry.key_id]
            return json.loads(
                key.decrypt(entry.sealed[:12], entry.sealed[12:], self.context(entry))
            )
        except (InvalidTag, KeyError, ValueError) as exc:
            raise Problem(
                "vault_unavailable", "The credential cannot be decrypted by the configured vault."
            ) from exc


def find(db, workspace, alias, *, lock=False):
    query = select(VaultEntry).where(
        VaultEntry.workspace_id == workspace, VaultEntry.alias == alias
    )
    return db.scalar(query.with_for_update() if lock else query)


def payload(db, workspace, alias, settings, kind):
    row = find(db, workspace, alias)
    if row is None:
        return None
    if row.kind != kind or row.revoked_at:
        raise Problem(
            "credential_unavailable", "The workspace credential is revoked or incompatible."
        )
    return Vault(settings).open(row)


def secret_values(db, workspace, settings):
    vault = Vault(settings)
    if not vault.keys:
        return ()
    result = set()
    rows = db.scalars(
        select(VaultEntry)
        .where(VaultEntry.workspace_id == workspace, VaultEntry.revoked_at.is_(None))
        .execution_options(yield_per=100)
    )
    for row in rows:
        try:
            data = vault.open(row)
        except Problem:
            continue
        result.update(
            value
            for key, value in data.items()
            if isinstance(value, str)
            and len(value) >= 6
            and (key in KEYS or key == "url" and row.kind in {"slack", "discord"})
        )
    return tuple(sorted(result, key=len, reverse=True))
