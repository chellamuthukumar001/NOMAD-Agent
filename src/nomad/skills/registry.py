"""Verified skill registry: Markdown+YAML source of truth synced with SQLite index."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from nomad.core.ids import utc_now
from nomad.core.models import SkillRecord, SkillStatus
from nomad.memory.embeddings import (
    Embedder,
    LocalHashEmbedder,
    approx_tokens,
    cosine_similarity,
    keyword_overlap,
)
from nomad.policy.audit import AuditLogger
from nomad.skills.format import SkillDocument, read_skill_file, write_skill_file
from nomad.skills.metrics import record_skill_outcome, should_auto_demote
from nomad.skills.verifier import SkillVerifier, VerificationReport
from nomad.storage.protocols import StorageProtocol


@dataclass(frozen=True)
class MatchedSkill:
    record: SkillRecord
    document: SkillDocument
    score: float


class SkillRegistry:
    """Manages candidate registration, sandboxed verification, promotion, rollback, retrieval."""

    def __init__(
        self,
        storage: StorageProtocol,
        skills_dir: Path,
        *,
        embedder: Embedder | None = None,
        audit: AuditLogger | None = None,
    ) -> None:
        self._storage = storage
        self._skills_dir = skills_dir
        self._skills_dir.mkdir(parents=True, exist_ok=True)
        self._embedder: Embedder = embedder or LocalHashEmbedder()
        self._audit = audit

    async def register_candidate(
        self,
        doc: SkillDocument,
        *,
        source_task_id: UUID | None = None,
        parent_version: str | None = None,
        user_id: str = "system",
    ) -> SkillRecord:
        """Persist candidate skill file and register it as CANDIDATE (not yet usable)."""
        path = write_skill_file(self._skills_dir, doc)
        emb_text = f"{doc.frontmatter.name} {doc.frontmatter.trigger} {doc.body}"
        rec = SkillRecord(
            slug=doc.frontmatter.slug,
            version=doc.frontmatter.version,
            status=SkillStatus.CANDIDATE,
            file_path=str(path),
            content_hash=doc.content_hash(),
            trigger_description=doc.frontmatter.trigger,
            required_tools=list(doc.frontmatter.required_tools),
            parameters=dict(doc.frontmatter.parameters),
            source_task_id=source_task_id,
            parent_version=parent_version,
            embedding=self._embedder.embed(emb_text),
            updated_at=utc_now(),
        )
        await self._storage.upsert_skill(rec)
        if self._audit is not None:
            await self._audit.append(
                event_type="skill.candidate_registered",
                user_id=user_id,
                task_id=source_task_id,
                payload={"slug": rec.slug, "version": rec.version, "hash": rec.content_hash},
            )
        return rec

    async def verify_and_promote(
        self,
        slug: str,
        version: str,
        verifier: SkillVerifier,
        *,
        user_id: str = "system",
    ) -> tuple[SkillRecord, VerificationReport]:
        """Run held-out sandbox verification; promote to ACTIVE only if score meets threshold."""
        rec = await self._storage.get_skill(slug, version)
        if rec is None:
            raise ValueError(f"Skill {slug}@{version} not found.")
        doc = read_skill_file(Path(rec.file_path))

        rec.status = SkillStatus.VERIFYING
        rec.updated_at = utc_now()
        await self._storage.upsert_skill(rec)

        report = await verifier.verify(doc)
        rec.verification_score = report.score
        rec.updated_at = utc_now()

        if report.passed:
            # Record previous active version as rollback target if not explicitly set.
            existing = await self._storage.list_skills(slug=slug, status=SkillStatus.ACTIVE)
            for old in existing:
                if old.version != version:
                    if rec.parent_version is None:
                        rec.parent_version = old.version
                    old.status = SkillStatus.RETIRED
                    old.updated_at = utc_now()
                    await self._storage.upsert_skill(old)
            rec.status = SkillStatus.ACTIVE
            event_type = "skill.promoted"
        else:
            rec.status = SkillStatus.DEMOTED
            event_type = "skill.verification_failed"

        await self._storage.upsert_skill(rec)
        if self._audit is not None:
            await self._audit.append(
                event_type=event_type,
                user_id=user_id,
                payload={
                    "slug": slug,
                    "version": version,
                    "passed": report.passed,
                    "score": report.score,
                    "threshold": report.threshold,
                    "parent_version": rec.parent_version,
                },
            )
        return rec, report

    async def record_usage(
        self,
        slug: str,
        version: str,
        *,
        succeeded: bool,
        cost_usd: float,
        latency_ms: float,
        failure_reason: str | None = None,
        min_samples: int = 3,
        demote_threshold: float = 0.70,
        user_id: str = "system",
    ) -> tuple[SkillRecord, SkillRecord | None]:
        """Update metrics and auto-demote/rollback if rolling success drops below threshold.

        Returns `(updated_record, rolled_back_to_record_or_None)`.
        """
        rec = await self._storage.get_skill(slug, version)
        if rec is None:
            raise ValueError(f"Skill {slug}@{version} not found.")

        record_skill_outcome(
            rec.metrics,
            succeeded=succeeded,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            failure_reason=failure_reason,
        )
        rec.updated_at = utc_now()
        rolled_back: SkillRecord | None = None

        if rec.status == SkillStatus.ACTIVE and should_auto_demote(
            rec.metrics, min_samples=min_samples, demote_threshold=demote_threshold
        ):
            rec.status = SkillStatus.DEMOTED
            if rec.parent_version:
                parent = await self._storage.get_skill(slug, rec.parent_version)
                if parent is not None:
                    parent.status = SkillStatus.ACTIVE
                    parent.updated_at = utc_now()
                    await self._storage.upsert_skill(parent)
                    rolled_back = parent
            if self._audit is not None:
                await self._audit.append(
                    event_type="skill.auto_demoted",
                    user_id=user_id,
                    payload={
                        "slug": slug,
                        "version": version,
                        "rolling_success_rate": rec.metrics.rolling_success_rate,
                        "rolled_back_to": rolled_back.version if rolled_back else None,
                    },
                )

        await self._storage.upsert_skill(rec)
        return rec, rolled_back

    async def match_active_skills(
        self,
        goal: str,
        *,
        min_relevance: float = 0.20,
        token_budget: int = 800,
    ) -> list[MatchedSkill]:
        """Semantically match ACTIVE skills only (candidates are never injected)."""
        q_emb = self._embedder.embed(goal)
        actives = await self._storage.list_skills(status=SkillStatus.ACTIVE)
        ranked: list[MatchedSkill] = []
        for rec in actives:
            path = Path(rec.file_path)
            if not path.exists():
                continue
            score = (
                0.55 * cosine_similarity(q_emb, rec.embedding)
                + 0.45 * keyword_overlap(goal, rec.trigger_description)
            )
            if score >= min_relevance:
                ranked.append(
                    MatchedSkill(record=rec, document=read_skill_file(path), score=round(score, 4))
                )
        ranked.sort(key=lambda m: m.score, reverse=True)

        selected: list[MatchedSkill] = []
        used_tokens = 0
        for item in ranked:
            cost = approx_tokens(item.document.body) + 20
            if used_tokens + cost > token_budget:
                break
            selected.append(item)
            used_tokens += cost
        return selected

    async def list_all(self, *, slug: str | None = None) -> list[SkillRecord]:
        return await self._storage.list_skills(slug=slug)

    async def sync_from_disk(self, *, activate_bundled: bool = True) -> int:
        """Reconcile `SKILL.md` files on disk with the storage index by content hash.

        New bundled skills are registered as ACTIVE (or CANDIDATE when `activate_bundled=False`).
        Existing records whose `content_hash` changed on disk are reset to CANDIDATE so manual
        edits are re-verified before reuse.
        """
        synced = 0
        for md_path in sorted(self._skills_dir.rglob("SKILL.md")):
            doc = read_skill_file(md_path)
            digest = doc.content_hash()
            emb_text = f"{doc.frontmatter.name} {doc.frontmatter.trigger} {doc.body}"
            existing = await self._storage.get_skill(
                doc.frontmatter.slug, doc.frontmatter.version
            )
            if existing is not None:
                if existing.content_hash == digest:
                    continue
                existing.content_hash = digest
                existing.file_path = str(md_path)
                existing.trigger_description = doc.frontmatter.trigger
                existing.required_tools = list(doc.frontmatter.required_tools)
                existing.parameters = dict(doc.frontmatter.parameters)
                existing.embedding = self._embedder.embed(emb_text)
                existing.status = SkillStatus.CANDIDATE
                existing.verification_score = None
                existing.updated_at = utc_now()
                await self._storage.upsert_skill(existing)
                synced += 1
                continue

            status = SkillStatus.ACTIVE if activate_bundled else SkillStatus.CANDIDATE
            rec = SkillRecord(
                slug=doc.frontmatter.slug,
                version=doc.frontmatter.version,
                status=status,
                file_path=str(md_path),
                content_hash=digest,
                trigger_description=doc.frontmatter.trigger,
                required_tools=list(doc.frontmatter.required_tools),
                parameters=dict(doc.frontmatter.parameters),
                verification_score=1.0 if activate_bundled else None,
                embedding=self._embedder.embed(emb_text),
                updated_at=utc_now(),
            )
            await self._storage.upsert_skill(rec)
            synced += 1
        return synced
