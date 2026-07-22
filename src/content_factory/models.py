from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PackKind(StrEnum):
    BRAND = "brand"
    STYLE = "style"
    PERSONA = "persona"
    FORMAT = "format"


class PackStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"


class AssetRole(StrEnum):
    FACTUAL_SOURCE = "factual_source"
    VISUAL_REFERENCE = "visual_reference"
    STYLE_REFERENCE = "style_reference"
    PERSONA_REFERENCE = "persona_reference"


class RightsStatus(StrEnum):
    OWNED = "owned"
    LICENSED = "licensed"
    CONSENTED = "consented"
    REFERENCE_ONLY = "reference_only"
    UNKNOWN = "unknown"


class JobStatus(StrEnum):
    QUEUED = "queued"
    ANALYZING = "analyzing"
    PLANNING = "planning"
    RENDERING = "rendering"
    QA = "qa"
    REVIEW = "review"
    APPROVED = "approved"
    EXPORTED = "exported"
    FAILED = "failed"


class IssueSeverity(StrEnum):
    WARNING = "warning"
    HARD = "hard"


class VisualKind(StrEnum):
    LIFESTYLE = "lifestyle"
    UGC_PHOTO = "ugc_photo"
    SOURCE_ASSET = "source_asset"
    PERSONA_SCENE = "persona_scene"
    SYNTHETIC_CINEMATIC_CHART = "synthetic_cinematic_chart"


class InputAsset(StrictModel):
    id: str
    filename: str
    stored_path: str
    mime_type: str
    byte_size: int
    sha256: str
    role: AssetRole
    rights_status: RightsStatus
    origin: str = "operator_upload"
    imported_at: str = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ReferenceAsset(StrictModel):
    filename: str
    sha256: str
    role: AssetRole
    rights_status: RightsStatus
    origin: str


class PackManifest(StrictModel):
    schema_version: int = 1
    id: str
    kind: PackKind
    name: str
    status: PackStatus = PackStatus.DRAFT
    prompt_file: str = "prompt.md"
    identity_file: str | None = None
    soul_file: str | None = None
    config_file: str | None = None
    references: list[ReferenceAsset] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not value or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789-" for char in value):
            raise ValueError("Pack id must be a lowercase slug.")
        return value


class PackSnapshot(StrictModel):
    id: str
    kind: PackKind
    name: str
    schema_version: int
    content_hash: str
    prompt: str
    identity: dict[str, Any] = Field(default_factory=dict)
    soul: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    reference_paths: list[str] = Field(default_factory=list)


class GenerationProfile(StrictModel):
    schema_version: int = 1
    id: str
    name: str
    brand_pack: str
    style_pack: str
    format_pack: str
    persona_pack: str | None = None
    promotion_mode: Literal["pinned_comment_only", "slide_cta", "none"] = "none"
    metadata: dict[str, Any] = Field(default_factory=dict)


class Claim(StrictModel):
    text: str
    supported: bool
    source_asset_ids: list[str] = Field(default_factory=list)


class SourceAnalysis(StrictModel):
    summary: str
    hook_patterns: list[str]
    narrative_beats: list[str]
    visual_traits: list[str]
    claims: list[Claim]
    warnings: list[str] = Field(default_factory=list)


class HookCandidate(StrictModel):
    id: str
    text: str
    family: str
    score: int = Field(ge=0, le=100)
    rationale: str


class SlidePlan(StrictModel):
    id: str
    role: str
    text: str
    visual_kind: VisualKind
    visual_intent: str
    text_position: Literal["top", "center", "bottom"] = "top"


class DeckPlan(StrictModel):
    id: str
    title: str
    hook_id: str
    caption: str
    pinned_comment: str = ""
    slides: list[SlidePlan]


class QAIssue(StrictModel):
    code: str
    severity: IssueSeverity
    message: str
    deck_id: str | None = None
    slide_id: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class SlideArtifact(StrictModel):
    slide: SlidePlan
    background_path: str
    composite_path: str
    background_sha256: str
    composite_sha256: str
    prompt_hash: str
    qa_issues: list[QAIssue] = Field(default_factory=list)


class DeckArtifact(StrictModel):
    plan: DeckPlan
    slides: list[SlideArtifact]
    contact_sheet_path: str
    qa_issues: list[QAIssue] = Field(default_factory=list)


class RevisionManifest(StrictModel):
    schema_version: int = 1
    id: str
    job_id: str
    parent_revision_id: str | None = None
    reason: str
    created_at: str = Field(default_factory=utc_now)
    profile_snapshot: dict[str, PackSnapshot]
    source_analysis: SourceAnalysis
    hooks: list[HookCandidate]
    decks: list[DeckArtifact]
    qa_issues: list[QAIssue] = Field(default_factory=list)

    @property
    def has_hard_issues(self) -> bool:
        issues = [*self.qa_issues]
        for deck in self.decks:
            issues.extend(deck.qa_issues)
            for slide in deck.slides:
                issues.extend(slide.qa_issues)
        return any(issue.severity == IssueSeverity.HARD for issue in issues)


class GenerationRequest(StrictModel):
    profile_id: str
    notes: str = ""
    asset_ids: list[str] = Field(default_factory=list)
    deck_count: int = Field(default=1, ge=1, le=10)
    seed: str = "auto"


class JobRecord(StrictModel):
    id: str
    status: JobStatus
    request: GenerationRequest
    created_at: str
    updated_at: str
    error: str = ""
    current_revision_id: str | None = None
    export_path: str | None = None


class PackCreateRequest(StrictModel):
    id: str
    kind: PackKind
    name: str
    prompt: str
    identity: dict[str, Any] = Field(default_factory=dict)
    soul: str = ""
    config: dict[str, Any] = Field(default_factory=dict)


class RevisionAction(StrictModel):
    action: Literal["edit_text", "reorder", "regenerate_background", "replace_background"]
    deck_id: str
    slide_id: str | None = None
    text: str | None = None
    slide_ids: list[str] = Field(default_factory=list)
    asset_id: str | None = None


class ReviewRequest(StrictModel):
    deck_id: str
    slide_id: str
    decision: Literal["approve", "reject"]
    note: str = ""
