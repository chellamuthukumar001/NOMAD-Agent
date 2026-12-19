"""Channel identity mapping and deny-by-default allowlist authorization."""

from __future__ import annotations

from nomad.core.errors import UnauthorizedSenderError
from nomad.core.models import UserIdentity


class IdentityAllowlist:
    """Maps (channel_type, external_id) -> UserIdentity, denying unknown senders by default."""

    def __init__(self, identities: list[UserIdentity] | None = None) -> None:
        self._map: dict[tuple[str, str], UserIdentity] = {}
        for ident in identities or []:
            self.register(ident)

    def register(self, identity: UserIdentity) -> None:
        self._map[(identity.channel_type, identity.external_id)] = identity

    def resolve(self, channel_type: str, external_id: str) -> UserIdentity:
        """Return authorized UserIdentity or raise UnauthorizedSenderError."""
        ident = self._map.get((channel_type, str(external_id)))
        if ident is None or not ident.allowed:
            raise UnauthorizedSenderError(
                f"Sender '{external_id}' on channel '{channel_type}' is not allowlisted."
            )
        return ident

    def is_allowed(self, channel_type: str, external_id: str) -> bool:
        ident = self._map.get((channel_type, str(external_id)))
        return ident is not None and ident.allowed
