from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import Settings, load_settings
from .corpus import CorpusStore
from .imports import AssetImporter
from .models import (
    AssetRole,
    GenerationRequest,
    PackCreateRequest,
    PackKind,
    ReviewRequest,
    RevisionAction,
    RightsStatus,
)
from .pipeline import Pipeline
from .providers import ContentProvider, build_provider
from .storage import Store


class ReferenceRequest(BaseModel):
    asset_ids: list[str]


class GeneratedReferenceRequest(BaseModel):
    prompt: str
    filename: str = "generated-reference.png"


def create_app(settings: Settings | None = None, provider: ContentProvider | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.ensure_directories()
    store = Store(settings.database_path)
    corpus = CorpusStore(settings.corpus_root)
    importer = AssetImporter(settings, store)
    provider = provider or build_provider(settings.provider)
    pipeline = Pipeline(settings, store, corpus, importer, provider)
    app = FastAPI(title="PhoneFarm Content Factory", version="0.1.0")
    app.state.settings = settings
    app.state.store = store
    app.state.corpus = corpus
    app.state.importer = importer
    app.state.pipeline = pipeline

    def handled(call):
        try:
            return call()
        except (ValueError, FileNotFoundError, FileExistsError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/status")
    def status():
        return {"ok": True, "provider": provider.name, "loopback_host": settings.host}

    @app.get("/font.ttf", include_in_schema=False)
    def font():
        return FileResponse(settings.font_path, media_type="font/ttf")

    @app.get("/api/packs")
    def packs(kind: PackKind | None = None):
        return corpus.list_packs(kind)

    @app.get("/api/profiles")
    def profiles():
        return [profile.model_dump(mode="json") for profile in corpus.list_profiles()]

    @app.post("/api/packs")
    def create_pack(request: PackCreateRequest):
        return handled(lambda: corpus.create_pack(request)).model_dump(mode="json")

    @app.post("/api/packs/{kind}/{pack_id}/references")
    def add_references(kind: PackKind, pack_id: str, request: ReferenceRequest):
        def operation():
            manifest = None
            for asset_id in request.asset_ids:
                asset = store.get_asset(asset_id)
                if not asset:
                    raise ValueError(f"Unknown asset: {asset_id}")
                manifest = corpus.add_reference(kind, pack_id, asset)
            return manifest or corpus.load_manifest(kind, pack_id)
        return handled(operation).model_dump(mode="json")

    @app.post("/api/packs/{kind}/{pack_id}/generate-reference")
    def generate_reference(kind: PackKind, pack_id: str, request: GeneratedReferenceRequest):
        def operation():
            manifest = corpus.load_manifest(kind, pack_id)
            pack_dir = corpus.pack_dir(kind, pack_id)
            reference_paths = [pack_dir / item.filename for item in manifest.references]
            payload = provider.generate_image(
                "Create a clean canonical visual reference. No readable text, logos, watermarks, or UI. "
                + request.prompt,
                reference_paths,
                f"pack-{pack_id}",
            )
            role = AssetRole.PERSONA_REFERENCE if kind == PackKind.PERSONA else AssetRole.STYLE_REFERENCE
            asset = importer.import_bytes(
                request.filename,
                payload,
                role,
                RightsStatus.OWNED,
                origin=f"generated:{provider.name}",
            )
            return corpus.add_reference(kind, pack_id, asset)
        return handled(operation).model_dump(mode="json")

    @app.post("/api/packs/{kind}/{pack_id}/approve")
    def approve_pack(kind: PackKind, pack_id: str):
        return handled(lambda: corpus.approve(kind, pack_id)).model_dump(mode="json")

    @app.get("/api/assets")
    def assets():
        return [asset.model_dump(mode="json") for asset in store.list_assets()]

    @app.post("/api/assets/import")
    async def import_assets(
        files: list[UploadFile] = File(...),
        role: AssetRole = Form(AssetRole.VISUAL_REFERENCE),
        rights_status: RightsStatus = Form(RightsStatus.UNKNOWN),
    ):
        imported = []
        for upload in files:
            payload = await upload.read(settings.max_upload_bytes + 1)
            imported.append(
                handled(
                    lambda upload=upload, payload=payload: importer.import_bytes(
                        upload.filename or "upload",
                        payload,
                        role,
                        rights_status,
                    )
                )
            )
        return [asset.model_dump(mode="json") for asset in imported]

    @app.get("/api/jobs")
    def jobs():
        return [job.model_dump(mode="json") for job in store.list_jobs()]

    @app.post("/api/jobs")
    def create_job(request: GenerationRequest):
        return handled(lambda: pipeline.create_job(request)).model_dump(mode="json")

    @app.post("/api/jobs/{job_id}/retry")
    def retry_job(job_id: str):
        handled(lambda: pipeline.run_job(job_id))
        return pipeline.job_detail(job_id)

    @app.get("/api/jobs/{job_id}")
    def job_detail(job_id: str):
        return handled(lambda: pipeline.job_detail(job_id))

    @app.post("/api/jobs/{job_id}/revisions")
    def revise(job_id: str, request: RevisionAction):
        return handled(lambda: pipeline.revise(job_id, request)).model_dump(mode="json")

    @app.post("/api/jobs/{job_id}/review")
    def review(job_id: str, request: ReviewRequest):
        return handled(lambda: pipeline.review(job_id, request))

    @app.post("/api/jobs/{job_id}/export")
    def export(job_id: str):
        archive = handled(lambda: pipeline.export(job_id))
        return FileResponse(archive, media_type="application/zip", filename=archive.name)

    @app.get("/api/jobs/{job_id}/artifacts/{revision_id}/{deck_id}/{slide_id}/{name}")
    def artifact(job_id: str, revision_id: str, deck_id: str, slide_id: str, name: str):
        if name not in {"background.png", "composite.png"}:
            raise HTTPException(status_code=404)
        path = (settings.jobs_root / job_id / "revisions" / revision_id / deck_id / slide_id / name).resolve()
        jobs_root = settings.jobs_root.resolve()
        if jobs_root not in path.parents or not path.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0])

    web_root = Path(__file__).parent / "web"
    app.mount("/", StaticFiles(directory=web_root, html=True), name="web")
    return app
