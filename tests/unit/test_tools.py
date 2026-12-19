"""Unit tests for file scoping, tool registry, and sandbox runners."""

from __future__ import annotations

from pathlib import Path

import pytest

from nomad.core.errors import ToolError
from nomad.core.ids import new_id
from nomad.core.models import ToolCall
from nomad.tools.files import (
    DeleteFileTool,
    ListFilesTool,
    ReadFileTool,
    WriteFileTool,
    resolve_scoped_path,
)
from nomad.tools.protocol import ToolContext
from nomad.tools.registry import ToolRegistry
from nomad.tools.shell import DockerSandboxRunner, LocalSubprocessSandboxRunner, RunCommandTool


def test_resolve_scoped_path_blocks_escape(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    assert resolve_scoped_path(ws, "sub/file.txt") == (ws / "sub/file.txt").resolve()
    with pytest.raises(ToolError, match="escapes"):
        resolve_scoped_path(ws, "../outside.txt")
    with pytest.raises(ToolError, match="escapes"):
        resolve_scoped_path(ws, str((tmp_path / "outside.txt").resolve()))


async def test_file_tools_round_trip(tmp_path: Path) -> None:
    ctx = ToolContext(task_id=new_id(), user_id="u1", workspace_dir=tmp_path)
    reg = ToolRegistry()
    reg.register(WriteFileTool())
    reg.register(ReadFileTool())
    reg.register(ListFilesTool())
    reg.register(DeleteFileTool())

    w = await reg.execute(
        ToolCall(id="1", name="write_file", arguments={"path": "hello.txt", "content": "world"}),
        ctx,
    )
    assert w.ok

    r = await reg.execute(ToolCall(id="2", name="read_file", arguments={"path": "hello.txt"}), ctx)
    assert r.ok
    assert r.output == "world"
    assert r.untrusted is True

    ls = await reg.execute(ToolCall(id="3", name="list_files", arguments={}), ctx)
    assert "hello.txt" in ls.output

    d = await reg.execute(
        ToolCall(id="4", name="delete_file", arguments={"path": "hello.txt"}), ctx
    )
    assert d.ok

    missing = await reg.execute(
        ToolCall(id="5", name="read_file", arguments={"path": "hello.txt"}), ctx
    )
    assert not missing.ok


def test_docker_sandbox_flags_are_hardened(tmp_path: Path) -> None:
    runner = DockerSandboxRunner(
        image="nomad-sandbox:latest",
        memory_limit="128m",
        cpu_limit=0.5,
        pids_limit=32,
    )
    args = runner.build_docker_args("python test.py", tmp_path)
    assert "--rm" in args
    assert "--read-only" in args
    assert "--network=none" in args
    assert "--cap-drop=ALL" in args
    assert "--security-opt=no-new-privileges" in args
    assert "--pids-limit=32" in args
    assert "--memory=128m" in args
    assert "--cpus=0.5" in args


async def test_local_sandbox_runs_python_and_times_out(tmp_path: Path) -> None:
    runner = LocalSubprocessSandboxRunner()
    script = tmp_path / "calc.py"
    script.write_text("print(2 + 40)", encoding="utf-8")

    ok = await runner.run("python calc.py", tmp_path, timeout_s=10.0)
    assert ok.exit_code == 0
    assert ok.stdout.strip() == "42"
    assert ok.timed_out is False

    tool = RunCommandTool(runner, timeout_s=0.3)
    ctx = ToolContext(task_id=new_id(), user_id="u1", workspace_dir=tmp_path)
    slow = await tool.execute({"command": 'python -c "import time; time.sleep(5)"'}, ctx)
    assert slow.ok is False
    assert slow.metadata["timed_out"] is True
