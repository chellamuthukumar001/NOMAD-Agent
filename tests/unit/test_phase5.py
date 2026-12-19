"""Phase 5 tests: multi-agent DAG, browser/vision, voice, Slack/WhatsApp, MCP market, teams."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from aegis.core.errors import ConfigError, ToolError
from aegis.core.models import ApprovalRequest, ModelResponse, PlanStep, RiskTier, Task, UserIdentity
from aegis.core.teams import Permission, TeamAccessControl, TeamRole
from aegis.gateway.auth import IdentityAllowlist
from aegis.gateway.slack_channel import SlackChannel
from aegis.gateway.voice import VoiceBridge
from aegis.gateway.whatsapp_channel import WhatsAppChannel
from aegis.models.mock import MockProvider
from aegis.orchestrator.multi_agent import LLMCritic, LLMPlanner, ParallelWorkerCoordinator
from aegis.tools.browser import BrowserObservation, BrowserTool
from aegis.tools.mcp_marketplace import MCPMarketplace, MCPMarketplaceEntry
from aegis.tools.protocol import ToolContext


async def test_multi_agent_planner_parallel_workers_and_critic() -> None:
    planner_model = MockProvider(
        responses=[
            ModelResponse(
                model="mock",
                content=json.dumps(
                    {
                        "steps": [
                            {
                                "id": "s1",
                                "title": "Fetch A",
                                "description": "Collect A",
                                "allowed_tools": ["read_file", "invented_hack_tool"],
                            },
                            {
                                "id": "s2",
                                "title": "Fetch B",
                                "description": "Collect B",
                                "allowed_tools": ["list_files"],
                            },
                            {
                                "id": "s3",
                                "title": "Merge",
                                "description": "Combine A and B",
                                "depends_on": ["s1", "s2"],
                                "allowed_tools": ["write_file"],
                            },
                        ]
                    }
                ),
            )
        ]
    )
    task = Task(user_id="alice", goal="Collect A & B in parallel then merge")
    plan = await LLMPlanner(planner_model).plan(
        task, ["read_file", "list_files", "write_file"]
    )
    # Planner may NOT invent unregistered tools.
    assert "invented_hack_tool" not in plan[0].allowed_tools
    assert len(plan) == 3

    seen_waves: list[str] = []

    async def worker(step: PlanStep, prev: dict[str, str]) -> str:
        seen_waves.append(step.id)
        if step.id == "s3":
            assert "s1" in prev and "s2" in prev
            return f"merged({prev['s1']},{prev['s2']})"
        return f"out_{step.id}"

    report = await ParallelWorkerCoordinator(worker, max_parallel=2).execute_plan(plan)
    assert report.waves_executed == 2
    assert report.failed_steps == {}
    assert report.completed_steps["s3"] == "merged(out_s1,out_s2)"

    critic_model = MockProvider(
        responses=[
            ModelResponse(
                model="mock",
                content=json.dumps({"passed": True, "summary": "All criteria met."}),
            )
        ]
    )
    verdict = await LLMCritic(critic_model).verify(
        task, report.completed_steps["s3"], had_tool_errors=False
    )
    assert verdict.passed is True


class _FakeBrowser:
    async def navigate(self, url: str) -> BrowserObservation:
        return BrowserObservation(
            url=url, title="Demo", text="Hello web", screenshot_png=b"\x89PNGdemo"
        )

    async def click(self, selector: str) -> BrowserObservation:
        return BrowserObservation(url="https://example.com", title="Clicked", text=selector)

    async def type_text(self, selector: str, text: str) -> BrowserObservation:
        return BrowserObservation(
            url="https://example.com", title="Typed", text=f"{selector}:{text}"
        )

    async def screenshot(self) -> bytes:
        return b"\x89PNGshot"


async def test_browser_tool_ssrf_and_untrusted_output(tmp_path: Path) -> None:
    tool = BrowserTool(_FakeBrowser())
    ctx = ToolContext(task_id=Task(user_id="u", goal="b").id, user_id="u", workspace_dir=tmp_path)
    ok = await tool.execute({"action": "navigate", "url": "https://example.com"}, ctx)
    assert ok.ok is True
    assert ok.untrusted is True
    assert "screenshot_b64" in ok.metadata

    with pytest.raises(ToolError, match="private/metadata"):
        await tool.execute({"action": "navigate", "url": "http://169.254.169.254/"}, ctx)


class _FakeSTT:
    async def transcribe(self, audio_bytes: bytes, *, mime_type: str = "audio/wav") -> str:
        return "  summarize my tasks  " if audio_bytes else ""


class _FakeTTS:
    async def synthesize(self, text: str, *, voice: str = "default") -> bytes:
        return f"AUDIO:{voice}:{text}".encode()


async def test_voice_bridge_roundtrip() -> None:
    bridge = VoiceBridge(_FakeSTT(), _FakeTTS())
    text = await bridge.handle_voice_input(b"wavbytes")
    assert text == "summarize my tasks"
    audio = await bridge.render_voice_output("Done!", voice="nova")
    assert audio == b"AUDIO:nova:Done!"


async def test_slack_and_whatsapp_channels() -> None:
    allow = IdentityAllowlist(
        [
            UserIdentity(user_id="alice", channel_type="slack", external_id="U1", allowed=True),
            UserIdentity(
                user_id="alice", channel_type="whatsapp", external_id="9199", allowed=True
            ),
        ]
    )
    t = Task(user_id="alice", goal="notify")
    req = ApprovalRequest(
        task_id=t.id,
        policy_decision_id=t.id,
        user_id="alice",
        channel_id="slack",
        tool_name="run_command",
        summary="Run tests",
        risk_tier=RiskTier.ALWAYS_ASK,
    )

    def ok_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
        slack = SlackChannel(
            bot_token="xoxb-fake", allowlist=allow, channel_id_target="C1", client=client
        )
        assert slack.authorize_sender("U1") is True
        assert slack.authorize_sender("U_BAD") is False
        assert (await slack.send_approval_prompt(req))["ok"] is True

        wa = WhatsAppChannel(
            access_token="wa-fake",
            phone_number_id="123",
            recipient_phone="9199",
            allowlist=allow,
            client=client,
        )
        assert wa.authorize_sender("9199") is True
        assert wa.authorize_sender("0000") is False
        assert (await wa.send_approval_prompt(req))["ok"] is True


def test_mcp_marketplace_pin_verification() -> None:
    market = MCPMarketplace()
    entry = MCPMarketplaceEntry(
        id="github-mcp",
        name="GitHub MCP",
        version="1.0.0",
        description="Read issues and PRs",
        transport="stdio",
        endpoint="npx @modelcontextprotocol/server-github",
        declared_permissions=["read:repo"],
    )
    market.register(entry)
    assert len(market.search("github")) == 1
    verified = market.verify_for_install("github-mcp")
    assert verified.default_risk_tier == RiskTier.ALWAYS_ASK

    with pytest.raises(ConfigError, match="pin mismatch"):
        market.verify_for_install("github-mcp", expected_sha256="deadbeef")


def test_team_rbac_and_tenant_isolation() -> None:
    rbac = TeamAccessControl()
    team_a = rbac.create_team(name="Alpha", slug="alpha", owner_user_id="alice")
    team_b = rbac.create_team(name="Beta", slug="beta", owner_user_id="bob")
    rbac.add_member(team_a.id, "carol", TeamRole.VIEWER)

    assert rbac.has_permission(team_a.id, "alice", Permission.EDIT_POLICY)
    assert rbac.has_permission(team_a.id, "carol", Permission.VIEW_TASKS)
    assert not rbac.has_permission(team_a.id, "carol", Permission.APPROVE_ACTIONS)
    # Cross-team isolation: Alice has zero access to Beta!
    assert not rbac.has_permission(team_b.id, "alice", Permission.VIEW_TASKS)
    with pytest.raises(PermissionError):
        rbac.require_permission(team_b.id, "alice", Permission.VIEW_TASKS)
