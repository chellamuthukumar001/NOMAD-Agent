"""Content-addressed file snapshot manager backing `nomad undo <task_id>`."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from nomad.core.models import FileSnapshot
from nomad.storage.protocols import StorageProtocol
from nomad.tools.files import resolve_scoped_path


@dataclass
class UndoReport:
    """Summary of reverting a task's file mutations."""

    task_id: UUID
    restored: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    skipped_conflicts: list[str] = field(default_factory=list)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SnapshotManager:
    """Records pre/post file hashes and restores previous contents safely."""

    def __init__(self, storage: StorageProtocol, snapshot_dir: Path) -> None:
        self._storage = storage
        self._snapshot_dir = snapshot_dir
        self._snapshot_dir.mkdir(parents=True, exist_ok=True)

    async def capture_before(
        self,
        *,
        task_id: UUID,
        step_seq: int,
        workspace_dir: Path,
        rel_path: str,
    ) -> FileSnapshot:
        target = resolve_scoped_path(workspace_dir, rel_path)
        existed = target.exists() and target.is_file()
        blob_path: str | None = None
        sha_before: str | None = None

        if existed:
            data = target.read_bytes()
            sha_before = _sha256_bytes(data)
            blob = self._snapshot_dir / sha_before
            if not blob.exists():
                blob.write_bytes(data)
            blob_path = str(blob)

        snap = FileSnapshot(
            task_id=task_id,
            step_seq=step_seq,
            path=rel_path,
            existed_before=existed,
            backup_blob_path=blob_path,
            sha256_before=sha_before,
        )
        return await self._storage.create_snapshot(snap)

    async def record_after(
        self,
        snapshot: FileSnapshot,
        workspace_dir: Path,
    ) -> FileSnapshot:
        target = resolve_scoped_path(workspace_dir, snapshot.path)
        if target.exists() and target.is_file():
            snapshot.sha256_after = _sha256_bytes(target.read_bytes())
        else:
            snapshot.sha256_after = None
        return await self._storage.update_snapshot(snapshot)

    async def undo_task(
        self,
        task_id: UUID,
        workspace_dir: Path,
        *,
        force: bool = False,
    ) -> UndoReport:
        """Revert un-reverted snapshots in reverse chronological order."""
        snapshots = await self._storage.list_snapshots(task_id)
        report = UndoReport(task_id=task_id)

        for snap in snapshots:
            if snap.reverted:
                continue
            target = resolve_scoped_path(workspace_dir, snap.path)
            current_hash = (
                _sha256_bytes(target.read_bytes())
                if target.exists() and target.is_file()
                else None
            )
            if not force and current_hash != snap.sha256_after:
                report.skipped_conflicts.append(
                    f"{snap.path} (modified externally since step {snap.step_seq})"
                )
                continue

            if snap.existed_before:
                if snap.backup_blob_path and Path(snap.backup_blob_path).exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(Path(snap.backup_blob_path).read_bytes())
                    report.restored.append(snap.path)
                else:
                    report.skipped_conflicts.append(f"{snap.path} (backup blob missing)")
                    continue
            elif target.exists() and target.is_file():
                target.unlink()
                report.deleted.append(snap.path)

            snap.reverted = True
            await self._storage.update_snapshot(snap)

        return report
