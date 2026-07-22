from __future__ import annotations

from dataclasses import dataclass

from .config import Settings
from .corpus import CorpusStore
from .imports import AssetImporter
from .pipeline import Pipeline
from .providers import ContentProvider, build_provider
from .storage import Store


@dataclass(frozen=True)
class Runtime:
    settings: Settings
    store: Store
    corpus: CorpusStore
    importer: AssetImporter
    provider: ContentProvider
    pipeline: Pipeline


def build_runtime(settings: Settings, provider: ContentProvider | None = None) -> Runtime:
    """Build the shared application graph used by the CLI and HTTP adapter."""
    settings.ensure_directories()
    store = Store(settings.database_path)
    corpus = CorpusStore(settings.corpus_root)
    importer = AssetImporter(settings, store)
    selected_provider = provider or build_provider(settings.provider)
    pipeline = Pipeline(settings, store, corpus, importer, selected_provider)
    return Runtime(settings, store, corpus, importer, selected_provider, pipeline)
