"""WhatsApp Cloud API channel adapter with allowlist auth and interactive approval buttons."""

from __future__ import annotations

from typing import Any

import httpx

from aegis.core.models import ApprovalRequest
from aegis.gateway.auth import IdentityAllowlist


class WhatsAppChannel:
    """Sends messages and interactive Approve/Deny prompts via Meta WhatsApp Cloud API."""

    def __init__(
        self,
        *,
        access_token: str,
        phone_number_id: str,
        recipient_phone: str,
        allowlist: IdentityAllowlist,
        api_version: str = "v20.0",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._token = access_token
        self._phone_number_id = phone_number_id
        self._recipient = recipient_phone
        self._allowlist = allowlist
        self._api_version = api_version
        self._external_client = client

    @property
    def channel_id(self) -> str:
        return "whatsapp"

    def authorize_sender(self, wa_phone: str) -> bool:
        return self._allowlist.is_allowed("whatsapp", wa_phone)

    async def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"https://graph.facebook.com/{self._api_version}/{self._phone_number_id}/messages"
        headers = {"Authorization": f"Bearer {self._token}"}
        if self._external_client is not None:
            resp = await self._external_client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return dict(resp.json())
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return dict(resp.json())

    async def send_message(self, text: str) -> None:
        await self._post(
            {
                "messaging_product": "whatsapp",
                "to": self._recipient,
                "type": "text",
                "text": {"body": text},
            }
        )

    async def on_progress(self, event: str, payload: dict[str, Any]) -> None:
        if event == "state" and payload.get("to") in {"done", "failed", "cancelled"}:
            await self.send_message(f"AEGIS task {payload['to']}: {payload.get('reason', '')}")

    async def send_approval_prompt(self, req: ApprovalRequest) -> dict[str, Any]:
        aid = str(req.id)
        return await self._post(
            {
                "messaging_product": "whatsapp",
                "to": self._recipient,
                "type": "interactive",
                "interactive": {
                    "type": "button",
                    "body": {"text": f"AEGIS Approval ({req.tool_name}): {req.summary[:800]}"},
                    "action": {
                        "buttons": [
                            {
                                "type": "reply",
                                "reply": {"id": f"approve_once:{aid}", "title": "Approve Once"},
                            },
                            {
                                "type": "reply",
                                "reply": {"id": f"deny:{aid}", "title": "Deny"},
                            },
                        ]
                    },
                },
            }
        )
