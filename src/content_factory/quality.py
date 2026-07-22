from __future__ import annotations

import re
from pathlib import Path

from PIL import Image

from .models import DeckPlan, IssueSeverity, QAIssue, SourceAnalysis, VisualKind


NUMBER_CLAIM = re.compile(r"(?:\$\s?\d[\d,.]*|\b\d+(?:\.\d+)?%|\b\d+[kKmMbB]\b)")
PROOF_LANGUAGE = re.compile(r"\b(?:this chart|the chart|proof|data shows|look at (?:this|the) chart|returns?|profit(?:ed|s)?)\b", re.I)
GUARANTEE_LANGUAGE = re.compile(r"\b(?:guaranteed?|risk[- ]free|always wins?|can't lose|cannot lose)\b", re.I)


def validate_plan(plan: DeckPlan, analysis: SourceAnalysis, expected_slide_count: int) -> list[QAIssue]:
    issues: list[QAIssue] = []
    if len(plan.slides) != expected_slide_count:
        issues.append(QAIssue(code="slide_count", severity=IssueSeverity.HARD, message=f"Expected {expected_slide_count} slides; received {len(plan.slides)}.", deck_id=plan.id))
    seen: set[str] = set()
    supported_numbers = {claim.text.lower() for claim in analysis.claims if claim.supported}
    for slide in plan.slides:
        compact = " ".join(slide.text.split())
        if not compact:
            issues.append(QAIssue(code="empty_text", severity=IssueSeverity.HARD, message="Slide text is empty.", deck_id=plan.id, slide_id=slide.id))
        if len(compact) > 180 or len(compact.split()) > 30:
            issues.append(QAIssue(code="text_too_long", severity=IssueSeverity.HARD, message="Slide text exceeds the bold-story text budget.", deck_id=plan.id, slide_id=slide.id))
        key = re.sub(r"\W+", " ", compact.lower()).strip()
        if key in seen:
            issues.append(QAIssue(code="duplicate_slide_text", severity=IssueSeverity.HARD, message="Slide text duplicates another slide.", deck_id=plan.id, slide_id=slide.id))
        seen.add(key)
        for numeric in NUMBER_CLAIM.findall(compact):
            if numeric.lower() not in supported_numbers:
                issues.append(QAIssue(code="unsupported_number", severity=IssueSeverity.HARD, message=f"Unsupported numeric claim: {numeric}", deck_id=plan.id, slide_id=slide.id))
        if GUARANTEE_LANGUAGE.search(compact):
            issues.append(QAIssue(code="guaranteed_financial_claim", severity=IssueSeverity.HARD, message="Guarantee or risk-free language is not allowed.", deck_id=plan.id, slide_id=slide.id))
        if slide.visual_kind == VisualKind.SYNTHETIC_CINEMATIC_CHART and PROOF_LANGUAGE.search(compact):
            issues.append(QAIssue(code="synthetic_visual_as_proof", severity=IssueSeverity.HARD, message="Synthetic chart imagery cannot be presented as evidence.", deck_id=plan.id, slide_id=slide.id))
    return issues


def validate_image(path: Path, *, slide_id: str, deck_id: str) -> list[QAIssue]:
    try:
        with Image.open(path) as image:
            image.load()
            if image.size != (1080, 1920):
                return [QAIssue(code="wrong_dimensions", severity=IssueSeverity.HARD, message=f"Expected 1080x1920; got {image.width}x{image.height}.", deck_id=deck_id, slide_id=slide_id)]
            if image.mode != "RGB":
                return [QAIssue(code="wrong_color_mode", severity=IssueSeverity.HARD, message=f"Expected sRGB-compatible RGB output; got {image.mode}.", deck_id=deck_id, slide_id=slide_id)]
    except Exception as exc:
        return [QAIssue(code="unreadable_image", severity=IssueSeverity.HARD, message=f"Rendered image is unreadable: {exc}", deck_id=deck_id, slide_id=slide_id)]
    return []
