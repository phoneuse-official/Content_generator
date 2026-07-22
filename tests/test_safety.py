from __future__ import annotations

import io

import pytest
from PIL import Image

from content_factory.corpus import CorpusStore
from content_factory.imports import AssetImporter
from content_factory.models import (
    AssetRole,
    DeckPlan,
    HookCandidate,
    PackCreateRequest,
    PackKind,
    RightsStatus,
    SlidePlan,
    SourceAnalysis,
    VisualKind,
)
from content_factory.providers import build_provider
from content_factory.quality import validate_plan
from content_factory.storage import Store


def png_bytes():
    output = io.BytesIO()
    Image.new("RGB", (400, 700), "navy").save(output, "PNG")
    return output.getvalue()


def test_persona_approval_requires_canonical_consent(settings):
    corpus = CorpusStore(settings.corpus_root)
    store = Store(settings.database_path)
    importer = AssetImporter(settings, store)
    corpus.create_pack(
        PackCreateRequest(
            id="maya",
            kind=PackKind.PERSONA,
            name="Maya",
            prompt="One consistent synthetic creator.",
            identity={"hair": "dark brown", "age_range": "25-30"},
            soul="Direct, curious, and understated.",
        )
    )
    with pytest.raises(ValueError, match="canonical reference"):
        corpus.approve(PackKind.PERSONA, "maya")
    unknown = importer.import_bytes(
        "maya.png", png_bytes(), AssetRole.PERSONA_REFERENCE, RightsStatus.UNKNOWN
    )
    corpus.add_reference(PackKind.PERSONA, "maya", unknown)
    with pytest.raises(ValueError, match="ownership, license, or consent"):
        corpus.approve(PackKind.PERSONA, "maya")


def test_synthetic_chart_proof_and_guarantees_fail_closed():
    plan = DeckPlan(
        id="deck-01",
        title="Unsafe",
        hook_id="hook-01",
        caption="",
        slides=[
            SlidePlan(
                id="slide-01",
                role="hook",
                text="This chart proves a guaranteed 50% return.",
                visual_kind=VisualKind.SYNTHETIC_CINEMATIC_CHART,
                visual_intent="fictional candles",
            )
        ],
    )
    issues = validate_plan(
        plan,
        SourceAnalysis(
            summary="test",
            hook_patterns=[],
            narrative_beats=[],
            visual_traits=[],
            claims=[],
        ),
        1,
    )
    assert {issue.code for issue in issues} >= {
        "unsupported_number",
        "guaranteed_financial_claim",
        "synthetic_visual_as_proof",
    }


def test_provider_never_falls_back_implicitly():
    with pytest.raises(RuntimeError, match="Unsupported"):
        build_provider("mystery")
