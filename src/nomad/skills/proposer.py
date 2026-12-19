"""Post-task reflection proposer that drafts candidate skills (never auto-activated)."""

from __future__ import annotations

import re

from nomad.core.models import Task, TraceEvent, TraceKind
from nomad.skills.format import SkillDocument, SkillFrontmatter, SkillTestCase


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return cleaned[:48] or "learned-skill"


class SkillProposer:
    """Proposes a reusable candidate SkillDocument from a successful task trace."""

    def propose_from_trace(
        self,
        *,
        task: Task,
        traces: list[TraceEvent],
        name: str | None = None,
        version: str = "0.1.0",
        verification_suite: list[SkillTestCase] | None = None,
        min_success_rate: float = 0.8,
        known_pitfalls: list[str] | None = None,
    ) -> SkillDocument:
        """Build a candidate skill from observed successful tool calls."""
        tool_steps: list[str] = []
        used_tools: list[str] = []
        seen_tools: set[str] = set()

        for ev in traces:
            if ev.kind == TraceKind.TOOL_CALL and ev.data.get("ok"):
                tname = str(ev.data.get("tool_name", ""))
                args = ev.data.get("arguments", {})
                if tname and tname not in seen_tools:
                    used_tools.append(tname)
                    seen_tools.add(tname)
                tool_steps.append(f"{len(tool_steps) + 1}. Call `{tname}` with args `{args}`.")

        skill_name = name or f"Procedure: {task.goal[:50].strip()}"
        slug = _slugify(name or task.goal[:40])
        pitfalls = list(known_pitfalls or [])
        if any(ev.kind == TraceKind.TOOL_CALL and not ev.data.get("ok") for ev in traces):
            pitfalls.append("Validate arguments and workspace paths before retrying failed steps.")

        body_lines = [
            f"# {skill_name}",
            "",
            "## Procedure",
            *(tool_steps or ["1. Follow the verified goal steps cleanly."]),
        ]
        if pitfalls:
            body_lines.extend(["", "## Known Pitfalls", *(f"- {p}" for p in pitfalls)])

        default_suite = verification_suite or [
            SkillTestCase(
                name="replay_goal_smoke",
                goal=task.goal,
                expected_substrings=[],
            )
        ]

        return SkillDocument(
            frontmatter=SkillFrontmatter(
                name=skill_name,
                slug=slug,
                version=version,
                trigger=task.goal,
                required_tools=used_tools,
                known_pitfalls=pitfalls,
                min_success_rate=min_success_rate,
                verification_suite=default_suite,
            ),
            body="\n".join(body_lines),
        )
