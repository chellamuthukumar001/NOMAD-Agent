"""Human-readable Markdown + YAML frontmatter format for AEGIS skills (`SKILL.md`)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from aegis.core.errors import ConfigError


class SkillTestCase(BaseModel):
    """Held-out test case executed in an isolated sandbox during skill verification."""

    name: str
    goal: str
    expected_substrings: list[str] = Field(default_factory=list)
    expected_files: list[str] = Field(default_factory=list)
    forbidden_substrings: list[str] = Field(default_factory=list)


class SkillFrontmatter(BaseModel):
    """Structured metadata stored in the YAML frontmatter of `SKILL.md`."""

    name: str
    slug: str
    version: str = "0.1.0"
    trigger: str
    required_tools: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    known_pitfalls: list[str] = Field(default_factory=list)
    min_success_rate: float = Field(default=0.8, ge=0.0, le=1.0)
    verification_suite: list[SkillTestCase] = Field(default_factory=list)


class SkillDocument(BaseModel):
    """Parsed `SKILL.md` combining frontmatter and step-by-step Markdown body."""

    frontmatter: SkillFrontmatter
    body: str

    def render_markdown(self) -> str:
        fm_yaml = yaml.safe_dump(
            self.frontmatter.model_dump(mode="json"),
            sort_keys=False,
            allow_unicode=False,
        ).strip()
        return f"---\n{fm_yaml}\n---\n\n{self.body.strip()}\n"

    def content_hash(self) -> str:
        return hashlib.sha256(self.render_markdown().encode("utf-8")).hexdigest()[:24]


def parse_skill_markdown(text: str) -> SkillDocument:
    """Parse a `SKILL.md` document containing `---` YAML frontmatter."""
    if not text.startswith("---"):
        raise ConfigError("SKILL.md must begin with YAML frontmatter delimited by '---'.")
    parts = text.split("---", 2)
    if len(parts) < 3:
        raise ConfigError("SKILL.md YAML frontmatter is missing its closing '---' delimiter.")
    try:
        raw_fm = yaml.safe_load(parts[1])
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML frontmatter in SKILL.md: {exc}") from exc
    if not isinstance(raw_fm, dict):
        raise ConfigError("SKILL.md frontmatter must be a YAML mapping.")
    fm = SkillFrontmatter.model_validate(raw_fm)
    return SkillDocument(frontmatter=fm, body=parts[2].strip())


def write_skill_file(base_dir: Path, doc: SkillDocument) -> Path:
    """Write `skills/<slug>/v<version>/SKILL.md` (preserving versioned history)."""
    skill_dir = base_dir / doc.frontmatter.slug / f"v{doc.frontmatter.version}"
    skill_dir.mkdir(parents=True, exist_ok=True)
    path = skill_dir / "SKILL.md"
    path.write_text(doc.render_markdown(), encoding="utf-8")
    return path


def read_skill_file(path: Path) -> SkillDocument:
    return parse_skill_markdown(path.read_text(encoding="utf-8"))
