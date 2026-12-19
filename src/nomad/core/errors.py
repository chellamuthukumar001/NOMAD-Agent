"""NOMAD exception hierarchy."""

from __future__ import annotations

from typing import Any


class NomadError(Exception):
    """Base error for all NOMAD domain failures."""


class ConfigError(NomadError):
    """Invalid or missing runtime configuration."""


class StorageError(NomadError):
    """Persistence layer error."""


class InvalidStateTransitionError(NomadError):
    """Attempted an illegal task state transition."""

    def __init__(self, current: str, target: str) -> None:
        super().__init__(f"Invalid task state transition: {current} -> {target}")
        self.current = current
        self.target = target


class BudgetExceededError(NomadError):
    """Task stopped because a configured budget limit was reached."""

    def __init__(self, dimension: str, limit: float, used: float, summary: str = "") -> None:
        msg = f"Budget exceeded for {dimension}: used {used} >= limit {limit}"
        if summary:
            msg = f"{msg}. {summary}"
        super().__init__(msg)
        self.dimension = dimension
        self.limit = limit
        self.used = used
        self.summary = summary


class ProviderError(NomadError):
    """Model provider failure."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable
        self.details = details or {}


class StructuredOutputError(ProviderError):
    """Model failed to emit output conforming to the requested schema."""


class ToolError(NomadError):
    """Tool invocation or validation error."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class SandboxError(ToolError):
    """Sandbox execution failure (Docker or local dev fallback)."""


class PolicyDeniedError(NomadError):
    """Raised when the policy engine blocks a tool invocation."""


class ApprovalDeniedError(NomadError):
    """Raised when a user denies or fails to approve a gated action."""


class UnauthorizedSenderError(NomadError):
    """Raised when an unknown or non-allowlisted channel identity sends a message."""
