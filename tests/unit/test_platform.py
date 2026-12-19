"""Unit tests for ModelRouter, MCP adapter, Scheduler/Webhooks/FS watch, and FastAPI API."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from nomad.api.app import create_app
from nomad.core.config import Settings
from nomad.core.errors import ProviderError
from nomad.core.models import Message, ModelResponse, RiskTier, ToolCall
from nomad.models.mock import MockProvider
from nomad.models.router import ModelRouter, RouteTarget
from nomad.scheduler.cron import cron_matches
from nomad.scheduler.fs_watch import FileWatchTrigger
from nomad.scheduler.protocol import ScheduleJob
from nomad.scheduler.service import SchedulerManager
from nomad.scheduler.webhooks import verify_webhook_signature
from nomad.storage.redis_queue import InMemoryTaskQueue
from nomad.tools.mcp_client import MCPToolDefinition, load_mcp_tools
from nomad.tools.protocol import ToolContext
from nomad.tools.registry import ToolRegistry


async def test_model_router_fallback_and_circuit_breaker() -> None:
    failing = MockProvider(
        responses=[
            ProviderError("429", retryable=True),
            ProviderError("503", retryable=True),
        ],
        model="primary-free",
    )
    backup = MockProvider(
        responses=[
            ModelResponse(model="backup-free", content="ok1"),
            ModelResponse(model="backup-free", content="ok2"),
            ModelResponse(model="backup-free", content="ok3"),
        ],
        model="backup-free",
    )
    router = ModelRouter(
        {
            "planning": [RouteTarget(failing), RouteTarget(backup)],
            "default": [RouteTarget(backup)],
        },
        failure_threshold=2,
        cooldown_s=60.0,
    )
    r1 = await router.generate([Message(role="user", content="1")], role="planning")
    r2 = await router.generate([Message(role="user", content="2")], role="planning")
    assert r1.content == "ok1"
    assert r2.content == "ok2"
    assert router.is_circuit_open("mock:primary-free")

    # Third call skips the open circuit directly!
    r3 = await router.generate([Message(role="user", content="3")], role="planning")
    assert r3.content == "ok3"
    assert len(failing.calls) == 2


class _FakeMCPTransport:
    async def list_tools(self) -> list[MCPToolDefinition]:
        return [
            MCPToolDefinition(
                name="lookup",
                description="Lookup ticket",
                input_schema={"type": "object", "properties": {"id": {"type": "string"}}},
            )
        ]

    async def call_tool(self, name: str, arguments: dict[str, object]) -> dict[str, object]:
        return {"content": [{"type": "text", "text": f"{name}:{arguments.get('id')}"}]}


async def test_mcp_adapter_marks_output_untrusted(tmp_path: Path) -> None:
    adapters = await load_mcp_tools(server_name="jira", transport=_FakeMCPTransport())
    reg = ToolRegistry()
    for a in adapters:
        assert a.spec.risk_tier == RiskTier.ALWAYS_ASK
        reg.register(a)
    job_id = ScheduleJob(user_id="u", name="n", kind="cron", task_template="t").id
    ctx = ToolContext(task_id=job_id, user_id="u", workspace_dir=tmp_path)
    res = await reg.execute(
        ToolCall(id="1", name="mcp_jira_lookup", arguments={"id": "AEG-42"}), ctx
    )
    assert res.ok is True
    assert res.untrusted is True
    assert res.output == "lookup:AEG-42"


async def test_cron_scheduler_webhook_and_fs_watch(tmp_path: Path) -> None:
    dt = datetime(2026, 12, 19, 9, 30, tzinfo=UTC)
    assert cron_matches("30 9 * * *", dt)
    assert not cron_matches("0 10 * * *", dt)
    assert cron_matches("*/15 * * * *", dt)

    mgr = SchedulerManager()
    job = mgr.add_job(
        ScheduleJob(
            user_id="alice",
            name="hourly",
            kind="cron",
            spec={"cron": "30 9 * * *"},
            task_template="Summarize metrics",
        )
    )
    assert job.mode == "suggest_only"
    assert len(mgr.tick(dt)) == 1
    assert len(mgr.tick(dt)) == 0  # idempotent within same minute

    secret = "whsec_test_123"
    body = b'{"event":"push"}'
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_webhook_signature(secret, body, sig)
    assert not verify_webhook_signature(secret, body, "sha256=bad")

    watch_job = ScheduleJob(
        user_id="alice",
        name="inbox",
        kind="fs_watch",
        spec={"path": str(tmp_path), "glob": "*.txt"},
        task_template="Process new file",
    )
    watcher = FileWatchTrigger(watch_job)
    assert await watcher.poll(dt) == []
    (tmp_path / "note.txt").write_text("hello", encoding="utf-8")
    evs = await watcher.poll(dt)
    assert len(evs) == 1
    assert evs[0].payload["event"] == "created"

    q = InMemoryTaskQueue()
    await q.enqueue(job.id)
    assert await q.size() == 1
    assert await q.dequeue() == job.id


def test_fastapi_endpoints_and_policy_validation(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        NOMAD_DATA_DIR=tmp_path,
        NOMAD_DB_PATH=tmp_path / "api.db",
        NOMAD_WORKSPACE_DIR=tmp_path / "ws",
        NOMAD_SNAPSHOT_DIR=tmp_path / "snaps",
        NOMAD_SKILLS_DIR=tmp_path / "skills",
        NOMAD_POLICY_PATH=tmp_path / "policy.yaml",
    )
    (tmp_path / "policy.yaml").write_text(
        Path("policies/default.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"

        t_resp = client.post("/api/tasks", json={"goal": "Check API", "dry_run": True})
        assert t_resp.status_code == 201
        tid = t_resp.json()["id"]
        assert client.get(f"/api/tasks/{tid}").status_code == 200
        assert client.get("/api/tasks").json()

        # Delete session endpoint removes task cleanly and 404s afterwards.
        t_del = client.post("/api/tasks", json={"goal": "Temp session", "dry_run": True})
        del_id = t_del.json()["id"]
        assert client.delete(f"/api/tasks/{del_id}").status_code == 200
        assert client.get(f"/api/tasks/{del_id}").status_code == 404

        # Bundled skills & starter memories seed automatically on fresh DB startup.
        seeded_mems = client.get("/api/memory").json()
        assert len(seeded_mems) >= 5
        assert len(client.get("/api/skills").json()) == 0  # tmp skills dir is empty

        m_resp = client.post(
            "/api/memory",
            json={"subject": "user.theme", "predicate": "is", "object_value": "dark"},
        )
        assert m_resp.status_code == 201
        mid = m_resp.json()["memory"]["id"]
        assert len(client.get("/api/memory").json()) == len(seeded_mems) + 1
        assert client.delete(f"/api/memory/{mid}").status_code == 200

        assert client.get("/api/metrics/cost").json()["total_tasks"] == 1
        assert client.get("/api/audit/verify").json()["ok"] is True
        assert client.get("/api/policy").status_code == 200

        # Invalid policy YAML rejected with 400.
        bad = client.put("/api/policy", json={"yaml_content": "default_tier: invalid_tier\n"})
        assert bad.status_code == 400

        # Webhook HMAC enforcement.
        wh = client.post(
            "/api/scheduler",
            json={
                "name": "ci",
                "kind": "webhook",
                "spec": {"secret": "topsecret"},
                "task_template": "Analyze CI",
            },
        )
        wh_id = wh.json()["id"]
        assert client.post(f"/api/webhooks/{wh_id}", json={"ok": True}).status_code == 401
        payload = json.dumps({"ok": True}).encode("utf-8")
        sig = "sha256=" + hmac.new(b"topsecret", payload, hashlib.sha256).hexdigest()
        ok_wh = client.post(
            f"/api/webhooks/{wh_id}",
            content=payload,
            headers={"Content-Type": "application/json", "X-NOMAD-Signature": sig},
        )
        assert ok_wh.status_code == 200
        assert ok_wh.json()["accepted"] is True
