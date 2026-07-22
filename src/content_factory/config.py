from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]


@dataclass(frozen=True)
class Settings:
    project_root: Path
    corpus_root: Path
    runtime_root: Path
    font_path: Path
    provider: str
    host: str
    port: int
    max_upload_bytes: int = 250 * 1024 * 1024
    max_image_pixels: int = 40_000_000
    max_video_seconds: int = 180
    image_retry_count: int = 2

    @property
    def database_path(self) -> Path:
        return self.runtime_root / "content_factory.sqlite3"

    @property
    def uploads_root(self) -> Path:
        return self.runtime_root / "uploads"

    @property
    def jobs_root(self) -> Path:
        return self.runtime_root / "jobs"

    @property
    def exports_root(self) -> Path:
        return self.runtime_root / "exports"

    def ensure_directories(self) -> None:
        for path in (
            self.runtime_root,
            self.uploads_root,
            self.jobs_root,
            self.exports_root,
        ):
            path.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    project_root = Path(os.environ.get("CONTENT_FACTORY_ROOT", PROJECT_ROOT)).resolve()
    runtime_root = Path(
        os.environ.get("CONTENT_FACTORY_RUNTIME", project_root / "runtime")
    ).resolve()
    settings = Settings(
        project_root=project_root,
        corpus_root=Path(
            os.environ.get("CONTENT_FACTORY_CORPUS", project_root / "corpus")
        ).resolve(),
        runtime_root=runtime_root,
        font_path=Path(
            os.environ.get(
                "CONTENT_FACTORY_FONT",
                project_root / "assets" / "fonts" / "InterVariable.ttf",
            )
        ).resolve(),
        provider=os.environ.get("CONTENT_FACTORY_PROVIDER", "openai").strip().lower(),
        host=os.environ.get("CONTENT_FACTORY_HOST", "127.0.0.1"),
        port=int(os.environ.get("CONTENT_FACTORY_PORT", "3011")),
    )
    if settings.host not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("The local content factory may only bind to a loopback host.")
    return settings
