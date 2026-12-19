"""Sandboxed shell/command execution: hardened Docker runner + dev-only local fallback."""

from __future__ import annotations

import asyncio
import logging
import os
import shlex
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Literal, Protocol

from aegis.core.config import Settings
from aegis.core.errors import SandboxError
from aegis.core.models import RiskTier, SandboxResult, ToolResult
from aegis.tools.protocol import ToolContext, ToolSpec

logger = logging.getLogger(__name__)

_MAX_OUTPUT_CHARS = 32_000


class SandboxRunner(Protocol):
    """Executes an untrusted command inside an isolated workspace."""

    @property
    def backend_name(self) -> str: ...

    async def run(
        self,
        command: str,
        workspace_dir: Path,
        *,
        timeout_s: float = 30.0,
    ) -> SandboxResult: ...


class DockerSandboxRunner:
    """Runs commands inside an ephemeral, read-only, no-network Docker container."""

    def __init__(
        self,
        *,
        image: str = "aegis-sandbox:latest",
        memory_limit: str = "256m",
        cpu_limit: float = 1.0,
        pids_limit: int = 64,
        allow_network: bool = False,
    ) -> None:
        self._image = image
        self._memory_limit = memory_limit
        self._cpu_limit = cpu_limit
        self._pids_limit = pids_limit
        self._allow_network = allow_network

    @property
    def backend_name(self) -> str:
        return "docker"

    def build_docker_args(self, command: str, workspace_dir: Path) -> list[str]:
        """Construct hardened `docker run` arguments (pure helper, unit-testable)."""
        ws = str(workspace_dir.resolve())
        args = [
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--pids-limit={self._pids_limit}",
            f"--memory={self._memory_limit}",
            f"--cpus={self._cpu_limit}",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--workdir",
            "/workspace",
            "--mount",
            f"type=bind,source={ws},target=/workspace",
        ]
        if not self._allow_network:
            args.append("--network=none")
        args.extend([self._image, "sh", "-c", command])
        return args

    async def run(
        self,
        command: str,
        workspace_dir: Path,
        *,
        timeout_s: float = 30.0,
    ) -> SandboxResult:
        if shutil.which("docker") is None:
            raise SandboxError(
                "Docker CLI is not installed or not on PATH. Install Docker, or explicitly set "
                "AEGIS_SANDBOX_BACKEND=local_dev for local development without container isolation."
            )
        workspace_dir.resolve().mkdir(parents=True, exist_ok=True)
        args = self.build_docker_args(command, workspace_dir)
        return await _exec_subprocess(
            args,
            cwd=workspace_dir.resolve(),
            env=_scrubbed_env(),
            timeout_s=timeout_s,
            backend="docker",
            display_command=command,
        )


class LocalSubprocessSandboxRunner:
    """Dev-only subprocess runner when Docker is unavailable.

    WARNING: Provides working-directory scoping, scrubbed environment variables, and
    hard timeouts, NOT OS-level container/network isolation. Never use for untrusted
    production workloads.
    """

    def __init__(self) -> None:
        self._warned = False

    @property
    def backend_name(self) -> str:
        return "local_dev"

    async def run(
        self,
        command: str,
        workspace_dir: Path,
        *,
        timeout_s: float = 30.0,
    ) -> SandboxResult:
        if not self._warned:
            logger.warning(
                "Using local_dev sandbox backend (no container/network isolation). "
                "Use DockerSandboxRunner for untrusted code."
            )
            self._warned = True

        ws = workspace_dir.resolve()
        ws.mkdir(parents=True, exist_ok=True)
        args = _build_local_argv(command)
        return await _exec_subprocess(
            args,
            cwd=ws,
            env=_scrubbed_env(),
            timeout_s=timeout_s,
            backend="local_dev",
            display_command=command,
        )


def _build_local_argv(command: str) -> list[str]:
    """Parse command safely into argv without invoking a shell when possible."""
    try:
        tokens = shlex.split(command, posix=(os.name != "nt"))
    except ValueError as exc:
        raise SandboxError(f"Could not parse command: {exc}") from exc
    if not tokens:
        raise SandboxError("Empty command is not allowed.")

    if os.name == "nt":
        tokens = [_strip_matching_quotes(tok) for tok in tokens]

    # Normalize bare 'python' / 'python3' to the current interpreter for portability.
    exe = tokens[0].lower()
    if exe in {"python", "python3"}:
        tokens[0] = sys.executable
    return tokens


def _strip_matching_quotes(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in {'"', "'"}:
        return token[1:-1]
    return token


def _scrubbed_env() -> dict[str, str]:
    """Pass only minimal safe environment variables to sandboxed processes."""
    allow_keys = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL")
    env = {k: os.environ[k] for k in allow_keys if k in os.environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    return env


async def _exec_subprocess(
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout_s: float,
    backend: str,
    display_command: str,
) -> SandboxResult:
    started = time.perf_counter()
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise SandboxError(f"Executable not found: {argv[0]}") from exc
    except OSError as exc:
        raise SandboxError(f"Failed to start command: {exc}") from exc

    timed_out = False
    try:
        raw_out, raw_err = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except TimeoutError:
        timed_out = True
        proc.kill()
        raw_out, raw_err = await proc.communicate()

    latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
    stdout = raw_out.decode("utf-8", errors="replace")
    stderr = raw_err.decode("utf-8", errors="replace")
    truncated = len(stdout) > _MAX_OUTPUT_CHARS or len(stderr) > _MAX_OUTPUT_CHARS
    if len(stdout) > _MAX_OUTPUT_CHARS:
        stdout = stdout[:_MAX_OUTPUT_CHARS] + "\n...[stdout truncated]"
    if len(stderr) > _MAX_OUTPUT_CHARS:
        stderr = stderr[:_MAX_OUTPUT_CHARS] + "\n...[stderr truncated]"

    backend_literal: Literal["docker", "local_dev"] = (
        "docker" if backend == "docker" else "local_dev"
    )
    return SandboxResult(
        backend=backend_literal,
        command=display_command,
        exit_code=-1 if timed_out else int(proc.returncode or 0),
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        latency_ms=latency_ms,
        truncated=truncated,
    )


def build_sandbox_runner(settings: Settings) -> SandboxRunner:
    """Create the configured SandboxRunner."""
    if settings.sandbox_backend == "docker":
        return DockerSandboxRunner(
            image=settings.docker_sandbox_image,
            memory_limit=settings.sandbox_memory_limit,
            cpu_limit=settings.sandbox_cpu_limit,
        )
    return LocalSubprocessSandboxRunner()


class RunCommandTool:
    """Run a command inside the configured sandbox rooted at the task workspace."""

    spec = ToolSpec(
        name="run_command",
        description=(
            "Execute a command (e.g. 'python script.py') inside the isolated task sandbox. "
            "No network access is available by default."
        ),
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command line to execute."}
            },
            "required": ["command"],
        },
        risk_tier=RiskTier.ALWAYS_ASK,
        produces_untrusted_output=True,
    )

    def __init__(self, runner: SandboxRunner, *, timeout_s: float = 30.0) -> None:
        self._runner = runner
        self._timeout_s = timeout_s

    @property
    def runner(self) -> SandboxRunner:
        return self._runner

    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        command = str(arguments.get("command", "")).strip()
        if not command:
            raise SandboxError("Argument 'command' must be a non-empty string.")
        result = await self._runner.run(command, ctx.workspace_dir, timeout_s=self._timeout_s)
        parts: list[str] = [f"exit_code={result.exit_code} backend={result.backend}"]
        if result.timed_out:
            parts.append("STATUS=TIMED_OUT")
        if result.stdout:
            parts.append(f"STDOUT:\n{result.stdout.rstrip()}")
        if result.stderr:
            parts.append(f"STDERR:\n{result.stderr.rstrip()}")
        output = "\n".join(parts)
        return ToolResult(
            tool_call_id="",
            tool_name=self.spec.name,
            ok=(result.exit_code == 0 and not result.timed_out),
            output=output,
            error=(f"Command timed out after {self._timeout_s}s." if result.timed_out else None),
            untrusted=True,
            metadata=result.model_dump(mode="json"),
        )
