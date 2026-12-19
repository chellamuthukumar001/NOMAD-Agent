"""Unit tests for episodic/semantic memory, contradictions, hybrid retrieval, consolidation."""

from __future__ import annotations

from datetime import timedelta

from nomad.core.ids import utc_now
from nomad.core.models import EpisodicMemory
from nomad.memory.consolidation import MemoryConsolidator
from nomad.memory.embeddings import LocalHashEmbedder
from nomad.memory.episodic import EpisodicStore
from nomad.memory.privacy import MemoryPrivacyService
from nomad.memory.retrieval import MemoryRetriever
from nomad.memory.seed import seed_starter_memories
from nomad.memory.semantic import SemanticStore
from nomad.policy.audit import AuditLogger
from nomad.storage.sqlite import SQLiteStorage


async def test_semantic_contradiction_supersedes_with_history(tmp_path) -> None:
    storage = SQLiteStorage(tmp_path / "mem.db")
    await storage.init()
    try:
        sem = SemanticStore(storage)
        m1, sup1 = await sem.remember(
            user_id="alice",
            subject="user.language",
            predicate="prefers",
            object_value="Java",
            provenance_excerpt="I usually write Java",
        )
        assert sup1 == []

        m2, sup2 = await sem.remember(
            user_id="alice",
            subject="user.language",
            predicate="prefers",
            object_value="Python",
            provenance_excerpt="Actually I prefer Python now",
        )
        assert len(sup2) == 1
        assert sup2[0].id == m1.id
        assert sup2[0].status == "superseded"
        assert sup2[0].superseded_by == m2.id

        active = await sem.list(user_id="alice", status="active")
        assert [m.object_value for m in active] == ["Python"]

        history = await sem.list(user_id="alice", status=None)
        assert len(history) == 2
    finally:
        await storage.close()


async def test_hybrid_retrieval_isolation_and_token_budget(tmp_path) -> None:
    storage = SQLiteStorage(tmp_path / "ret.db")
    await storage.init()
    try:
        sem = SemanticStore(storage)
        ep = EpisodicStore(storage)
        await sem.remember(
            user_id="alice",
            subject="project.nomad",
            predicate="uses",
            object_value="SQLite WAL mode for local persistence",
        )
        await sem.remember(
            user_id="alice",
            subject="user.editor",
            predicate="likes",
            object_value="VS Code dark theme",
        )
        # Bob's memory must never leak into Alice's retrieval.
        await sem.remember(
            user_id="bob",
            subject="project.nomad",
            predicate="secret",
            object_value="BOB_PRIVATE_SQLITE_NOTE",
        )
        await ep.record(
            user_id="alice",
            summary="Configured SQLite WAL checkpoints and traced replay",
            importance=0.9,
        )

        retriever = MemoryRetriever(storage, token_budget=60, min_relevance=0.2)
        bundle = await retriever.retrieve(user_id="alice", query="SQLite WAL persistence")
        rendered = bundle.render_prompt_block()
        assert "SQLite" in rendered
        assert "BOB_PRIVATE" not in rendered
        assert bundle.estimated_tokens <= 60
    finally:
        await storage.close()


async def test_consolidation_and_privacy_export_purge(tmp_path) -> None:
    storage = SQLiteStorage(tmp_path / "cons.db")
    await storage.init()
    try:
        old_ts = utc_now() - timedelta(days=30)
        emb = LocalHashEmbedder()
        for i in range(4):
            await storage.create_episodic(
                EpisodicMemory(
                    user_id="alice",
                    summary=f"Old build task {i}",
                    importance=0.6,
                    embedding=emb.embed(f"Old build task {i}"),
                    created_at=old_ts,
                )
            )
        await SemanticStore(storage).remember(
            user_id="alice",
            subject="user.tz",
            predicate="is",
            object_value="IST",
        )
        report = await MemoryConsolidator(storage).run(
            user_id="alice", consolidate_after_days=14.0, min_episodes_to_rollup=3
        )
        assert report.episodes_consolidated == 4

        active_eps = await storage.list_episodic(user_id="alice", include_consolidated=False)
        assert len(active_eps) == 1
        assert "Consolidated 4 episodes" in active_eps[0].summary

        privacy = MemoryPrivacyService(storage, AuditLogger(storage))
        exported = await privacy.export_all("alice")
        assert len(exported["episodic"]) == 5  # 4 original + 1 rollup
        assert len(exported["semantic"]) == 1

        ep_del, sem_del = await privacy.delete_all("alice")
        assert ep_del == 5
        assert sem_del == 1
        assert await storage.list_semantic(user_id="alice", status=None) == []
    finally:
        await storage.close()


async def test_seed_starter_memories_is_idempotent(tmp_path) -> None:
    storage = SQLiteStorage(tmp_path / "seed.db")
    await storage.init()
    try:
        assert await seed_starter_memories(storage, "u1") is True
        assert await seed_starter_memories(storage, "u1") is False
        assert len(await storage.list_semantic(user_id="u1", status="active")) == 5
        assert len(await storage.list_episodic(user_id="u1")) == 2
    finally:
        await storage.close()
