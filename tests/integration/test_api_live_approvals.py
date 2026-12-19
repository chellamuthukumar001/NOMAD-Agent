"""E2E test: live FastAPI task execution -> awaiting_approval -> approve via API -> done."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from aegis.api.app import create_app
from aegis.core.config import Settings
from aegis.core.models import ModelResponse, ToolCall
from aegis.models.mock import MockProvider


def test_api_live_task_interactive_approval_flow(tmp_path: Path) -> None:
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text(
        Path("policies/default.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    settings = Settings(
        _env_file=None,
        AEGIS_PROVIDER="mock",
        AEGIS_SANDBOX_BACKEND="local_dev",
        AEGIS_DATA_DIR=tmp_path,
        AEGIS_DB_PATH=tmp_path / "live.db",
        AEGIS_WORKSPACE_DIR=tmp_path / "ws",
        AEGIS_SNAPSHOT_DIR=tmp_path / "snaps",
        AEGIS_SKILLS_DIR=tmp_path / "skills",
        AEGIS_POLICY_PATH=policy_file,
    )
    provider = MockProvider(
        responses=[
            ModelResponse(
                model="mock",
                tool_calls=[
                    ToolCall(
                        id="w1",
                        name="write_file",
                        arguments={"path": "approved.txt", "content": "verified!"},
                    )
                ],
            ),
            ModelResponse(model="mock", content="Created approved.txt after approval."),
        ]
    )
    app = create_app(settings, provider=provider)
    with TestClient(app) as client:
        created = client.post(
            "/api/tasks", json={"goal": "Create approved.txt", "execute": True}
        )
        assert created.status_code == 201
        task_id = created.json()["id"]

        # Wait briefly for background task to pause at awaiting_approval.
        pending_id = None
        for _ in range(50):
            approvals = client.get("/api/approvals?status=pending").json()
            if approvals:
                pending_id = approvals[0]["id"]
                break
            time.sleep(0.05)
        assert pending_id is not None

        decided = client.post(
            f"/api/approvals/{pending_id}/decide", json={"decision": "approve_once"}
        )
        assert decided.status_code == 200
        assert decided.json()["live"] is True

        final_status = None
        for _ in range(50):
            t = client.get(f"/api/tasks/{task_id}").json()
            if t["status"] in {"done", "failed", "cancelled"}:
                final_status = t["status"]
                break
            time.sleep(0.05)
        assert final_status == "done"
        assert (tmp_path / "ws" / task_id / "approved.txt").read_text() == "verified!"

        audit_check = client.get("/api/audit/verify").json()
        assert audit_check["ok"] is True
        replay = client.get(f"/api/tasks/{task_id}/replay").json()
        assert replay["final_status"] == "done"
        assert replay["tool_calls"] == 1
