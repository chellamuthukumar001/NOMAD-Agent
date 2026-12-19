"""Multi-user & team RBAC support with strict tenant isolation."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from aegis.core.ids import new_id, utc_now


class TeamRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class Permission(StrEnum):
    VIEW_TASKS = "view_tasks"
    RUN_TASKS = "run_tasks"
    APPROVE_ACTIONS = "approve_actions"
    MANAGE_SKILLS = "manage_skills"
    EDIT_POLICY = "edit_policy"
    MANAGE_MEMBERS = "manage_members"


_ROLE_PERMISSIONS: dict[TeamRole, frozenset[Permission]] = {
    TeamRole.VIEWER: frozenset({Permission.VIEW_TASKS}),
    TeamRole.MEMBER: frozenset({Permission.VIEW_TASKS, Permission.RUN_TASKS}),
    TeamRole.ADMIN: frozenset(
        {
            Permission.VIEW_TASKS,
            Permission.RUN_TASKS,
            Permission.APPROVE_ACTIONS,
            Permission.MANAGE_SKILLS,
            Permission.EDIT_POLICY,
        }
    ),
    TeamRole.OWNER: frozenset(Permission),
}


class Team(BaseModel):
    id: UUID = Field(default_factory=new_id)
    name: str
    slug: str
    created_at: datetime = Field(default_factory=utc_now)


class TeamMember(BaseModel):
    team_id: UUID
    user_id: str
    role: TeamRole = TeamRole.VIEWER
    added_at: datetime = Field(default_factory=utc_now)


class TeamAccessControl:
    """Enforces role permissions strictly scoped to a single team ID."""

    def __init__(self) -> None:
        self._teams: dict[UUID, Team] = {}
        self._members: dict[tuple[UUID, str], TeamMember] = {}

    def create_team(self, *, name: str, slug: str, owner_user_id: str) -> Team:
        team = Team(name=name, slug=slug)
        self._teams[team.id] = team
        self.add_member(team.id, owner_user_id, TeamRole.OWNER)
        return team

    def add_member(self, team_id: UUID, user_id: str, role: TeamRole) -> TeamMember:
        if team_id not in self._teams:
            raise ValueError(f"Unknown team: {team_id}")
        member = TeamMember(team_id=team_id, user_id=user_id, role=role)
        self._members[(team_id, user_id)] = member
        return member

    def has_permission(self, team_id: UUID, user_id: str, perm: Permission) -> bool:
        member = self._members.get((team_id, user_id))
        if member is None:
            return False
        return perm in _ROLE_PERMISSIONS[member.role]

    def require_permission(self, team_id: UUID, user_id: str, perm: Permission) -> None:
        if not self.has_permission(team_id, user_id, perm):
            raise PermissionError(
                f"User '{user_id}' lacks permission '{perm.value}' in team {team_id}."
            )
