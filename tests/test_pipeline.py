from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from content_factory.corpus import CorpusStore
from content_factory.imports import AssetImporter
from content_factory.models import (
    GenerationRequest,
    ReviewRequest,
    RevisionAction,
)
from content_factory.pipeline import Pipeline
from content_factory.providers import MockProvider
from content_factory.storage import Store


def build(settings):
    store = Store(settings.database_path)
    corpus = CorpusStore(settings.corpus_root)
    importer = AssetImporter(settings, store)
    return store, Pipeline(settings, store, corpus, importer, MockProvider())


def generate(settings):
    store, pipeline = build(settings)
    job = pipeline.create_job(
        GenerationRequest(
            profile_id="dapital-wealth",
            notes="A late-night observer learned to watch the sequence instead of the noise.",
        ),
        asynchronous=False,
    )
    return store, pipeline, store.get_job(job.id)


def approve_all(pipeline: Pipeline, job_id: str):
    detail = pipeline.job_detail(job_id)
    revision = detail["revision"]
    for deck in revision["decks"]:
        for item in deck["slides"]:
            pipeline.review(
                job_id,
                ReviewRequest(
                    deck_id=deck["plan"]["id"],
                    slide_id=item["slide"]["id"],
                    decision="approve",
                ),
            )


def test_full_generation_review_and_safe_export(settings):
    store, pipeline, job = generate(settings)
    assert job.status == "review"
    detail = pipeline.job_detail(job.id)
    revision = detail["revision"]
    assert len(revision["decks"][0]["slides"]) == 6
    for item in revision["decks"][0]["slides"]:
        with Image.open(item["composite_path"]) as image:
            assert image.size == (1080, 1920)
            assert image.mode == "RGB"
    approve_all(pipeline, job.id)
    assert store.get_job(job.id).status == "approved"
    archive = pipeline.export(job.id)
    with zipfile.ZipFile(archive) as exported:
        names = exported.namelist()
        assert "post_001/01.png" in names
        manifest = json.loads(exported.read("manifest.json"))
    serialized = json.dumps(manifest)
    assert "prompt" not in serialized
    assert "soul" not in serialized
    assert str(settings.runtime_root) not in serialized


def test_revision_is_append_only_and_invalidates_approval(settings):
    store, pipeline, job = generate(settings)
    approve_all(pipeline, job.id)
    before = pipeline.job_detail(job.id)["revision"]
    first = before["decks"][0]["slides"][0]
    revised = pipeline.revise(
        job.id,
        RevisionAction(
            action="edit_text",
            deck_id=before["decks"][0]["plan"]["id"],
            slide_id=first["slide"]["id"],
            text="The obvious signal was never the useful one.",
        ),
    )
    assert revised.parent_revision_id == before["id"]
    assert store.get_revision(before["id"]) is not None
    assert store.review_state(revised.id) == {}
    with pytest.raises(ValueError, match="Every slide"):
        pipeline.export(job.id)
