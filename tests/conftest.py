from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from content_factory.config import Settings


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    project = Path(__file__).parents[1]
    corpus = tmp_path / "corpus"
    shutil.copytree(project / "corpus", corpus)
    value = Settings(
        project_root=project,
        corpus_root=corpus,
        runtime_root=tmp_path / "runtime",
        font_path=project / "assets" / "fonts" / "InterVariable.ttf",
        provider="mock",
        host="127.0.0.1",
        port=3011,
    )
    value.ensure_directories()
    return value
