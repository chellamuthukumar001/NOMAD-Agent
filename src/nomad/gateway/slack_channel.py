"""Slack channel adapter with allowlist auth and Block Kit interactive approval prompts."""

from __future__ import annotations

from typing import Any

import httpx

from nomad.core.models import ApprovalRequest
from nomad.gateway.auth import IdentityAllowlist


class SlackChannel:
    """Posts messages and rich Block Kit approval cards via Slack Web API."""

    def __init__(
        self,
        *,
        bot_token: str,
        allowlist: IdentityAllowlist,
        channel_id_target: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bot_token = bot_token
        self._allowlist = allowlist
        self._target = channel_id_target
        self._external_client = client

    @property
    def channel_id(self) -> str:
        return "slack"

    def authorize_sender(self, slack_user_id: str) -> bool:
        return self._allowlist.is_allowed("slack", slack_user_id)

    async def _post(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"https://slack.com/api/{method}"
        headers = {"Authorization": f"Bearer {self._bot_token}"}
        if self._external_client is not None:
            resp = await self._external_client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return dict(resp.json())
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return dict(resp.json())

    async def send_message(self, text: str) -> None:
        await self._post("chat.postMessage", {"channel": self._target, "text": text})

    async def on_progress(self, event: str, payload: dict[str, Any]) -> None:
        if event == "state" and payload.get("to") in {"done", "failed", "cancelled"}:
            await self.send_message(f"NOMAD task *{payload['to']}*: {payload.get('reason', '')}")

    def build_approval_blocks(self, req: ApprovalRequest) -> list[dict[str, Any]]:
        aid = str(req.id)
        return [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*NOMAD Approval Required* (`{req.risk_tier.value}`)\n"
                        f"*Tool:* `{req.tool_name}`\n{req.summary}"
                    ),
                },
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve Once"},
                        "style": "primary",
                        "action_id": f"approve_once:{aid}",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Deny"},
                        "style": "danger",
                        "action_id": f"deny:{aid}",
                    },
                ],
            },
        ]

    async def send_approval_prompt(self, req: ApprovalRequest) -> dict[str, Any]:
        return await self._post(
            "chat.postMessage",
            {
                "channel": self._target,
                "text": f"Approval required: {req.tool_name}",
                "blocks": self.build_approval_blocks(req),
            },
        )
