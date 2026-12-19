"""Phase 5 (Extend) demo: parallel DAG Planner/Worker/Critic + marketplace + team RBAC."""

from __future__ import annotations

import asyncio
import json

from rich.console import Console

from aegis.core.models import ModelResponse, PlanStep, Task
from aegis.core.teams import Permission, TeamAccessControl, TeamRole
from aegis.models.mock import MockProvider
from aegis.orchestrator.multi_agent import LLMCritic, LLMPlanner, ParallelWorkerCoordinator
from aegis.tools.mcp_marketplace import MCPMarketplace, MCPMarketplaceEntry


async def run_demo() -> None:
    console = Console()
    task = Task(
        user_id="alice",
        goal="Analyze backend & frontend health in parallel, then write a combined report.",
        success_criteria=["backend checked", "frontend checked", "combined summary produced"],
    )
    planner_llm = MockProvider(
        responses=[
            ModelResponse(
                model="mock",
                content=json.dumps(
                    {
                        "steps": [
                            {
                                "id": "w1",
                                "title": "Check backend",
                                "description": "Inspect backend tests",
                                "allowed_tools": ["list_files"],
                            },
                            {
                                "id": "w2",
                                "title": "Check frontend",
                                "description": "Inspect web build",
                                "allowed_tools": ["list_files"],
                            },
                            {
                                "id": "merge",
                                "title": "Combine report",
                                "description": "Merge worker outputs",
                                "depends_on": ["w1", "w2"],
                                "allowed_tools": ["write_file"],
                            },
                        ]
                    }
                ),
            )
        ]
    )
    plan = await LLMPlanner(planner_llm).plan(task, ["list_files", "write_file"])

    async def worker(step: PlanStep, prev: dict[str, str]) -> str:
        await asyncio.sleep(0.01)
        if step.id == "merge":
            return f"Combined report: {prev['w1']} + {prev['w2']}"
        return f"{step.id}:healthy"

    wave_report = await ParallelWorkerCoordinator(worker, max_parallel=2).execute_plan(plan)
    critic_llm = MockProvider(
        responses=[
            ModelResponse(
                model="mock",
                content=json.dumps({"passed": True, "summary": "All 3 criteria verified."}),
            )
        ]
    )
    verdict = await LLMCritic(critic_llm).verify(
        task, wave_report.completed_steps["merge"], had_tool_errors=False
    )
    console.print(
        f"[bold cyan]Parallel Multi-Agent:[/bold cyan] {len(plan)} steps in "
        f"{wave_report.waves_executed} waves -> critic passed={verdict.passed} ({verdict.summary})"
    )

    market = MCPMarketplace()
    market.register(
        MCPMarketplaceEntry(
            id="github-mcp",
            name="GitHub MCP",
            version="1.0.0",
            description="Issues and PR integration",
            transport="stdio",
            endpoint="npx @modelcontextprotocol/server-github",
            declared_permissions=["read:repo"],
        )
    )
    verified = market.verify_for_install("github-mcp")
    console.print(
        f"[bold green]MCP Marketplace Verified:[/bold green] {verified.id}@{verified.version} "
        f"sha256={verified.manifest_sha256[:12]}... risk={verified.default_risk_tier.value}"
    )

    rbac = TeamAccessControl()
    team = rbac.create_team(name="Platform", slug="platform", owner_user_id="alice")
    rbac.add_member(team.id, "viewer-1", TeamRole.VIEWER)
    console.print(
        f"[bold yellow]Team RBAC:[/bold yellow] alice.edit_policy="
        f"{rbac.has_permission(team.id, 'alice', Permission.EDIT_POLICY)} · "
        f"viewer-1.approve={rbac.has_permission(team.id, 'viewer-1', Permission.APPROVE_ACTIONS)}"
    )


if __name__ == "__main__":
    asyncio.run(run_demo())
