"""Curated MCP tool marketplace with SHA-256 manifest pinning for supply-chain safety."""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel, Field

from aegis.core.errors import ConfigError
from aegis.core.models import RiskTier


class MCPMarketplaceEntry(BaseModel):
    """Signed/pinned metadata for a discoverable MCP server integration."""

    id: str
    name: str
    version: str
    description: str
    transport: str  # "stdio" | "http"
    endpoint: str
    declared_permissions: list[str] = Field(default_factory=list)
    default_risk_tier: RiskTier = RiskTier.ALWAYS_ASK
    manifest_sha256: str = ""

    def compute_manifest_hash(self) -> str:
        payload = {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "transport": self.transport,
            "endpoint": self.endpoint,
            "declared_permissions": sorted(self.declared_permissions),
            "default_risk_tier": self.default_risk_tier.value,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class MCPMarketplace:
    """Searchable registry enforcing hash-pin verification prior to installation."""

    def __init__(self, entries: list[MCPMarketplaceEntry] | None = None) -> None:
        self._entries: dict[str, MCPMarketplaceEntry] = {}
        for entry in entries or []:
            self.register(entry)

    def register(self, entry: MCPMarketplaceEntry) -> None:
        if not entry.manifest_sha256:
            entry = entry.model_copy(update={"manifest_sha256": entry.compute_manifest_hash()})
        self._entries[entry.id] = entry

    def search(self, query: str = "") -> list[MCPMarketplaceEntry]:
        q = query.lower().strip()
        items = list(self._entries.values())
        if not q:
            return items
        return [
            e
            for e in items
            if q in e.name.lower() or q in e.description.lower() or q in e.id.lower()
        ]

    def verify_for_install(
        self, entry_id: str, *, expected_sha256: str | None = None
    ) -> MCPMarketplaceEntry:
        """Verify manifest integrity before allowing an MCP server to be loaded."""
        entry = self._entries.get(entry_id)
        if entry is None:
            raise ConfigError(f"MCP marketplace entry '{entry_id}' not found.")
        actual = entry.compute_manifest_hash()
        if entry.manifest_sha256 and actual != entry.manifest_sha256:
            raise ConfigError(
                f"MCP manifest hash mismatch for '{entry_id}': "
                f"expected {entry.manifest_sha256}, got {actual}."
            )
        if expected_sha256 and actual != expected_sha256:
            raise ConfigError(
                f"MCP manifest pin mismatch for '{entry_id}': "
                f"expected {expected_sha256}, got {actual}."
            )
        return entry
