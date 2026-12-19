"""Telegram Bot API channel with allowlist auth and inline approval buttons.

Uses httpx directly against the official Bot API (no extra heavy dependencies).
"""

from __future__ import annotations

from typing import Any

import httpx

from nomad.core.models import ApprovalRequest
from nomad.gateway.auth import IdentityAllowlist
from nomad.policy.approvals import ApprovalDecisionKind

_API_BASE = "https://api.telegram.org"


class TelegramChannel:
    """Sends messages & rich inline Approve/Session/Deny prompts via Telegram Bot API."""

    def __init__(
        self,
        *,
        bot_token: str,
        allowlist: IdentityAllowlist,
        chat_id: str,
        timeout_s: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bot_token = bot_token
        self._allowlist = allowlist
        self._chat_id = str(chat_id)
        self._timeout_s = timeout_s
        self._external_client = client
        self._last_update_id: int | None = None

    @property
    def channel_id(self) -> str:
        return "telegram"

    def _url(self, method: str) -> str:
        return f"{_API_BASE}/bot{self._bot_token}/{method}"

    async def _post(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self._external_client is not None:
            resp = await self._external_client.post(self._url(method), json=payload)
            resp.raise_for_status()
            return dict(resp.json())
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            resp = await client.post(self._url(method), json=payload)
            resp.raise_for_status()
            return dict(resp.json())

    async def send_message(self, text: str) -> None:
        await self._post("sendMessage", {"chat_id": self._chat_id, "text": text})

    async def on_progress(self, event: str, payload: dict[str, Any]) -> None:
        if event == "state" and payload.get("to") in {"done", "failed", "cancelled"}:
            await self.send_message(
                f"NOMAD task state: {payload['to']} ({payload.get('reason', '')})"
            )

    def authorize_sender(self, sender_id: str) -> bool:
        """Return True only when the Telegram numeric user ID is allowlisted."""
        return self._allowlist.is_allowed("telegram", str(sender_id))

    async def request_approval(self, req: ApprovalRequest) -> ApprovalDecisionKind:
        """Send inline approval buttons and wait for an allowlisted callback decision."""
        aid = str(req.id)
        warning = (
            "\nWARNING: Untrusted input flagged for injection!"
            if any(t.injection_flagged for t in req.taint_context)
            else ""
        )
        text = (
            f"NOMAD Approval Required ({req.risk_tier.value})\n"
            f"Tool: {req.tool_name}\n"
            f"{req.summary}{warning}"
        )
        buttons: list[dict[str, str]] = [
            {"text": "Approve Once", "callback_data": f"approve_once:{aid}"},
            {"text": "Deny", "callback_data": f"deny:{aid}"},
        ]
        if req.risk_tier.value == "ask_once_per_session" and not any(
            t.injection_flagged for t in req.taint_context
        ):
            buttons.insert(
                1, {"text": "Approve Session", "callback_data": f"approve_session:{aid}"}
            )

        await self._post(
            "sendMessage",
            {
                "chat_id": self._chat_id,
                "text": text,
                "reply_markup": {"inline_keyboard": [buttons]},
            },
        )
        return await self._poll_callback(aid)

    async def _poll_callback(self, approval_id: str) -> ApprovalDecisionKind:
        params: dict[str, Any] = {"timeout": 25, "allowed_updates": ["callback_query"]}
        if self._last_update_id is not None:
            params["offset"] = self._last_update_id + 1

        data = await self._post("getUpdates", params)
        for update in data.get("result") or []:
            uid = update.get("update_id")
            if isinstance(uid, int):
                self._last_update_id = uid
            cb = update.get("callback_query")
            if not isinstance(cb, dict):
                continue
            sender = str((cb.get("from") or {}).get("id", ""))
            if not self.authorize_sender(sender):
                # Silently reject non-allowlisted callback senders.
                continue
            cb_data = str(cb.get("data", ""))
            if ":" not in cb_data:
                continue
            action, target_id = cb_data.split(":", 1)
            if target_id != approval_id:
                continue
            if action == "approve_once":
                return "approve_once"
            if action == "approve_session":
                return "approve_session"
            if action == "deny":
                return "deny"
        return "expired"
