"""Repositório chave/valor para configuracoes de runtime (ex: chat pareado do Telegram)."""

from __future__ import annotations

from datetime import datetime, timezone


class SettingsRepo:
    def __init__(self, store) -> None:
        self.store = store

    def get(self, key: str, default: str | None = None) -> str | None:
        row = self.store.query_one("SELECT value FROM settings WHERE key = ?", (key,))
        return row["value"] if row else default

    def set(self, key: str, value: str) -> None:
        self.store.execute(
            """
            INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, value, datetime.now(timezone.utc).isoformat()),
        )

    def delete(self, key: str) -> None:
        self.store.execute("DELETE FROM settings WHERE key = ?", (key,))
