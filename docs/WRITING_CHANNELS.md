# Writing NOMAD Channels

Every channel (`cli`, `telegram`, `slack`, `whatsapp`) implements the `Channel` protocol in `src/nomad/gateway/protocol.py`:

- `channel_id`: unique short identifier (`"discord"`, `"matrix"`, etc.).
- `send_message(text)`: outbound message delivery.
- `on_progress(event, payload)`: state/model/tool progress rendering.
- Optional `request_approval(req) -> ApprovalDecisionKind`: returns `"approve_once"`, `"approve_session"`, `"deny"`, or `"expired"`.

## Security Requirement
Always check inbound sender IDs (including approval button callbacks!) through `IdentityAllowlist` (`src/nomad/gateway/auth.py`). Unknown or non-allowlisted senders receive zero access.
