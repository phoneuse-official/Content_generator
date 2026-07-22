from __future__ import annotations

import hashlib
import json
import shutil
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from .config import Settings
from .corpus import CorpusStore
from .imports import AssetImporter, IMAGE_SUFFIXES, VIDEO_SUFFIXES
from .models import (
    DeckArtifact,
    GenerationRequest,
    IssueSeverity,
    JobRecord,
    JobStatus,
    QAIssue,
    RevisionAction,
    RevisionManifest,
    ReviewRequest,
    SlideArtifact,
    VisualKind,
    utc_now,
)
from .providers import ContentProvider
from .quality import validate_image, validate_plan
from .renderer import contact_sheet, normalize_background, render_composite, sha256_file
from .storage import Store


class Pipeline:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        corpus: CorpusStore,
        importer: AssetImporter,
        provider: ContentProvider,
    ):
        self.settings = settings
        self.store = store
        self.corpus = corpus
        self.importer = importer
        self.provider = provider
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="content-factory")
        self._locks: dict[str, threading.Lock] = {}

    def create_job(self, request: GenerationRequest, *, asynchronous: bool = True) -> JobRecord:
        self.corpus.load_profile(request.profile_id)
        missing = [asset_id for asset_id in request.asset_ids if not self.store.get_asset(asset_id)]
        if missing:
            raise ValueError(f"Unknown input assets: {', '.join(missing)}")
        now = utc_now()
        job = JobRecord(
            id=f"job-{uuid.uuid4().hex[:12]}",
            status=JobStatus.QUEUED,
            request=request,
            created_at=now,
            updated_at=now,
        )
        self.store.create_job(job)
        if asynchronous:
            self._executor.submit(self.run_job, job.id)
        else:
            self.run_job(job.id)
        return self.store.get_job(job.id) or job

    def run_job(self, job_id: str) -> None:
        lock = self._locks.setdefault(job_id, threading.Lock())
        if not lock.acquire(blocking=False):
            raise RuntimeError("Job is already running.")
        try:
            job = self._require_job(job_id)
            self.store.update_job(job_id, status=JobStatus.ANALYZING, error="")
            profile = self.corpus.load_profile(job.request.profile_id)
            job_root = self.settings.jobs_root / job_id
            snapshot_root = job_root / "corpus-snapshot"
            packs = self.corpus.snapshot_profile(profile, snapshot_root)
            input_images = self._input_images(job.request.asset_ids)
            analysis = self.provider.analyze_source(job.request.notes, input_images)
            self.store.update_job(job_id, status=JobStatus.PLANNING)
            hooks = self.provider.generate_hooks(
                analysis, packs, max(6, job.request.deck_count), job.request.seed
            )
            plans = [
                self.provider.plan_deck(
                    analysis,
                    hooks[index],
                    packs,
                    index,
                    job.request.seed,
                    profile.promotion_mode,
                )
                for index in range(job.request.deck_count)
            ]
            expected_count = int(packs["format"].config.get("slide_count", 6))
            plan_issues = [
                issue
                for plan in plans
                for issue in validate_plan(plan, analysis, expected_count)
            ]
            revision_id = f"rev-{uuid.uuid4().hex[:12]}"
            revision_root = job_root / "revisions" / revision_id
            self.store.update_job(job_id, status=JobStatus.RENDERING)
            decks = [
                self._render_deck(
                    plan,
                    revision_root / plan.id,
                    packs,
                    input_images,
                    job.request.seed,
                )
                for plan in plans
            ]
            self.store.update_job(job_id, status=JobStatus.QA)
            revision = RevisionManifest(
                id=revision_id,
                job_id=job_id,
                reason="initial_generation",
                profile_snapshot=packs,
                source_analysis=analysis,
                hooks=hooks,
                decks=decks,
                qa_issues=plan_issues,
            )
            self._save_revision(revision)
            self.store.update_job(
                job_id,
                status=JobStatus.REVIEW,
                current_revision_id=revision.id,
            )
        except Exception as exc:
            self.store.update_job(job_id, status=JobStatus.FAILED, error=str(exc))
        finally:
            lock.release()

    def revise(self, job_id: str, action: RevisionAction) -> RevisionManifest:
        job = self._require_job(job_id)
        current = self._current_revision(job)
        revision = current.model_copy(deep=True)
        revision.id = f"rev-{uuid.uuid4().hex[:12]}"
        revision.parent_revision_id = current.id
        revision.reason = action.action
        revision.created_at = utc_now()
        revision_root = self.settings.jobs_root / job_id / "revisions" / revision.id
        deck = next((value for value in revision.decks if value.plan.id == action.deck_id), None)
        if not deck:
            raise ValueError("Unknown deck.")
        if action.action == "reorder":
            expected = {slide.slide.id for slide in deck.slides}
            if set(action.slide_ids) != expected or len(action.slide_ids) != len(expected):
                raise ValueError("Reorder must include every slide exactly once.")
            order = {slide_id: index for index, slide_id in enumerate(action.slide_ids)}
            deck.slides.sort(key=lambda item: order[item.slide.id])
            deck.plan.slides.sort(key=lambda item: order[item.id])
        else:
            artifact = next((value for value in deck.slides if value.slide.id == action.slide_id), None)
            if not artifact:
                raise ValueError("Unknown slide.")
            if action.action == "edit_text":
                if action.text is None:
                    raise ValueError("Text is required.")
                artifact.slide.text = action.text.strip()
            elif action.action == "replace_background":
                asset = self.store.get_asset(action.asset_id or "")
                if not asset or Path(asset.stored_path).suffix.lower() not in IMAGE_SUFFIXES:
                    raise ValueError("Replacement requires an imported image asset.")
                artifact.background_path = str(Path(asset.stored_path).resolve())
                artifact.prompt_hash = hashlib.sha256(b"operator-replacement").hexdigest()
                artifact.qa_issues = []
            elif action.action == "regenerate_background":
                prompt = self._image_prompt(artifact.slide, revision.profile_snapshot)
                target = revision_root / deck.plan.id / artifact.slide.id
                replacement = self._generate_background(
                    prompt,
                    target,
                    artifact.slide.visual_kind,
                    revision.profile_snapshot,
                    [],
                    f"{job.request.seed}-{revision.id}",
                )
                artifact.background_path = str(replacement[0])
                artifact.prompt_hash = hashlib.sha256(prompt.encode()).hexdigest()
                artifact.qa_issues = replacement[1]
        self._rerender_revision(revision, revision_root)
        expected_count = int(revision.profile_snapshot["format"].config.get("slide_count", 6))
        revision.qa_issues = [
            issue
            for value in revision.decks
            for issue in validate_plan(value.plan, revision.source_analysis, expected_count)
        ]
        self._save_revision(revision)
        self.store.update_job(
            job_id, status=JobStatus.REVIEW, current_revision_id=revision.id, error=""
        )
        return revision

    def review(self, job_id: str, request: ReviewRequest) -> dict[str, str]:
        job = self._require_job(job_id)
        revision = self._current_revision(job)
        artifact = next(
            (
                slide
                for deck in revision.decks
                if deck.plan.id == request.deck_id
                for slide in deck.slides
                if slide.slide.id == request.slide_id
            ),
            None,
        )
        if not artifact:
            raise ValueError("Unknown slide.")
        if request.decision == "approve" and any(
            issue.severity == IssueSeverity.HARD for issue in artifact.qa_issues
        ):
            raise ValueError("Resolve hard QA issues before approving this slide.")
        self.store.add_review_event(
            revision.id, request.deck_id, request.slide_id, request.decision, request.note
        )
        state = self.store.review_state(revision.id)
        all_ids = [slide.slide.id for deck in revision.decks for slide in deck.slides]
        if not revision.has_hard_issues and all(state.get(slide_id) == "approve" for slide_id in all_ids):
            self.store.update_job(job_id, status=JobStatus.APPROVED)
        else:
            self.store.update_job(job_id, status=JobStatus.REVIEW)
        return state

    def export(self, job_id: str) -> Path:
        job = self._require_job(job_id)
        revision = self._current_revision(job)
        state = self.store.review_state(revision.id)
        all_slides = [slide for deck in revision.decks for slide in deck.slides]
        if revision.has_hard_issues:
            raise ValueError("Export is blocked by hard QA issues.")
        if not all(state.get(slide.slide.id) == "approve" for slide in all_slides):
            raise ValueError("Every slide in the current revision must be approved before export.")
        export_root = self.settings.exports_root / job_id / revision.id
        if export_root.exists():
            shutil.rmtree(export_root)
        export_root.mkdir(parents=True)
        public_decks: list[dict[str, object]] = []
        for deck_index, deck in enumerate(revision.decks, start=1):
            post = export_root / f"post_{deck_index:03d}"
            post.mkdir()
            slides_public: list[dict[str, str]] = []
            for index, slide in enumerate(deck.slides, start=1):
                target = post / f"{index:02d}.png"
                shutil.copy2(slide.composite_path, target)
                slides_public.append(
                    {
                        "id": slide.slide.id,
                        "filename": target.name,
                        "sha256": sha256_file(target),
                        "visual_kind": slide.slide.visual_kind,
                        "qa": "passed",
                    }
                )
            (post / "caption.txt").write_text(deck.plan.caption.strip() + "\n", encoding="utf-8")
            if deck.plan.pinned_comment.strip():
                (post / "pinned_comment.txt").write_text(
                    deck.plan.pinned_comment.strip() + "\n", encoding="utf-8"
                )
            shutil.copy2(deck.contact_sheet_path, post / "preview.jpg")
            public_decks.append(
                {"id": deck.plan.id, "title": deck.plan.title, "slides": slides_public}
            )
        manifest = {
            "schema_version": 1,
            "job_id": job_id,
            "revision_id": revision.id,
            "created_at": utc_now(),
            "provider": self.provider.name,
            "pack_hashes": {
                kind: pack.content_hash for kind, pack in revision.profile_snapshot.items()
            },
            "decks": public_decks,
        }
        (export_root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        archive = export_root.parent / f"{revision.id}.zip"
        archive.unlink(missing_ok=True)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
            for path in sorted(export_root.rglob("*")):
                if path.is_file():
                    output.write(path, path.relative_to(export_root))
        self.store.update_job(job_id, status=JobStatus.EXPORTED, export_path=str(archive))
        return archive

    def job_detail(self, job_id: str) -> dict[str, object]:
        job = self._require_job(job_id)
        result: dict[str, object] = {"job": job.model_dump(mode="json")}
        if job.current_revision_id:
            revision = self.store.get_revision(job.current_revision_id)
            if revision:
                result["revision"] = revision.model_dump(mode="json")
                result["review"] = self.store.review_state(revision.id)
        return result

    def _render_deck(self, plan, root: Path, packs, input_images, seed: str) -> DeckArtifact:
        root.mkdir(parents=True, exist_ok=True)
        artifacts: list[SlideArtifact] = []
        accepted_backgrounds: list[Path] = []
        for slide in plan.slides:
            prompt = self._image_prompt(slide, packs)
            refs = [*map(Path, packs["style"].reference_paths)]
            if slide.visual_kind == VisualKind.PERSONA_SCENE and "persona" in packs:
                refs.extend(map(Path, packs["persona"].reference_paths))
            elif slide.visual_kind == VisualKind.SOURCE_ASSET:
                refs.extend(input_images[:4])
            background, provider_issues = self._generate_background(
                prompt,
                root / slide.id,
                slide.visual_kind,
                packs,
                accepted_backgrounds,
                seed,
                refs,
            )
            composite = root / slide.id / "composite.png"
            render_composite(background, slide.text, slide.text_position, self.settings.font_path, composite)
            issues = [
                issue.model_copy(update={"deck_id": plan.id, "slide_id": slide.id})
                for issue in provider_issues
            ]
            issues.extend(validate_image(composite, slide_id=slide.id, deck_id=plan.id))
            artifacts.append(
                SlideArtifact(
                    slide=slide,
                    background_path=str(background),
                    composite_path=str(composite),
                    background_sha256=sha256_file(background),
                    composite_sha256=sha256_file(composite),
                    prompt_hash=hashlib.sha256(prompt.encode()).hexdigest(),
                    qa_issues=issues,
                )
            )
            if not any(issue.severity == IssueSeverity.HARD for issue in issues):
                accepted_backgrounds.append(background)
        preview = root / "contact-sheet.jpg"
        contact_sheet([Path(item.composite_path) for item in artifacts], preview)
        return DeckArtifact(plan=plan, slides=artifacts, contact_sheet_path=str(preview))

    def _generate_background(
        self,
        prompt: str,
        root: Path,
        visual_kind: VisualKind,
        packs,
        prior_paths: list[Path],
        seed: str,
        refs: list[Path] | None = None,
    ) -> tuple[Path, list[QAIssue]]:
        root.mkdir(parents=True, exist_ok=True)
        style_refs = list(map(Path, packs["style"].reference_paths))
        persona = packs.get("persona")
        persona_refs = list(map(Path, persona.reference_paths)) if persona else []
        identity = persona.identity if persona else {}
        issues: list[QAIssue] = []
        normalized = root / "background.png"
        retry_prompt = prompt
        for attempt in range(self.settings.image_retry_count + 1):
            raw = root / f"raw-{attempt + 1:02d}.png"
            raw.write_bytes(self.provider.generate_image(retry_prompt, refs or [], f"{seed}-{attempt}"))
            normalize_background(raw, normalized)
            issues = self.provider.review_background(
                normalized, visual_kind, style_refs, persona_refs, identity, prior_paths
            )
            if not any(issue.severity == IssueSeverity.HARD for issue in issues):
                break
            retry_prompt += "\nPrevious visual QA failed: " + "; ".join(
                issue.message for issue in issues
            )
        return normalized, issues

    @staticmethod
    def _image_prompt(slide, packs) -> str:
        persona = packs.get("persona")
        persona_context = (
            f"Canonical persona identity: {json.dumps(persona.identity)}. "
            if slide.visual_kind == VisualKind.PERSONA_SCENE and persona
            else ""
        )
        return "\n".join(
            [
                "Create one vertical 9:16 photographic background for a bold-text social slideshow.",
                packs["style"].prompt.strip(),
                persona_context,
                f"Scene intent: {slide.visual_intent}",
                "Leave the requested caption zone visually quiet. Do not render captions.",
                "No readable words, numbers, prices, tickers, logos, watermarks, or recognizable app UI.",
                "Any market chart is fictional cinematic texture only, never evidence or a real instrument.",
            ]
        )

    def _rerender_revision(self, revision: RevisionManifest, root: Path) -> None:
        for deck in revision.decks:
            deck_root = root / deck.plan.id
            deck_root.mkdir(parents=True, exist_ok=True)
            for artifact in deck.slides:
                slide_root = deck_root / artifact.slide.id
                slide_root.mkdir(parents=True, exist_ok=True)
                source = Path(artifact.background_path)
                background = slide_root / "background.png"
                normalize_background(source, background)
                composite = slide_root / "composite.png"
                render_composite(
                    background,
                    artifact.slide.text,
                    artifact.slide.text_position,
                    self.settings.font_path,
                    composite,
                )
                artifact.background_path = str(background)
                artifact.composite_path = str(composite)
                artifact.background_sha256 = sha256_file(background)
                artifact.composite_sha256 = sha256_file(composite)
                artifact.qa_issues = [
                    *artifact.qa_issues,
                    *validate_image(
                        composite, slide_id=artifact.slide.id, deck_id=deck.plan.id
                    ),
                ]
            preview = deck_root / "contact-sheet.jpg"
            contact_sheet([Path(item.composite_path) for item in deck.slides], preview)
            deck.contact_sheet_path = str(preview)

    def _input_images(self, asset_ids: list[str]) -> list[Path]:
        paths: list[Path] = []
        for asset_id in asset_ids:
            asset = self.store.get_asset(asset_id)
            if not asset:
                continue
            suffix = Path(asset.stored_path).suffix.lower()
            if suffix in IMAGE_SUFFIXES:
                paths.append(Path(asset.stored_path))
            elif suffix in VIDEO_SUFFIXES:
                paths.extend(self.importer.sample_video_frames(asset))
        return paths

    def _save_revision(self, revision: RevisionManifest) -> None:
        root = self.settings.jobs_root / revision.job_id / "revisions" / revision.id
        root.mkdir(parents=True, exist_ok=True)
        (root / "revision.json").write_text(revision.model_dump_json(indent=2) + "\n", encoding="utf-8")
        self.store.save_revision(revision)

    def _require_job(self, job_id: str) -> JobRecord:
        job = self.store.get_job(job_id)
        if not job:
            raise KeyError(f"Unknown job: {job_id}")
        return job

    def _current_revision(self, job: JobRecord) -> RevisionManifest:
        if not job.current_revision_id:
            raise ValueError("Job does not have a generated revision.")
        revision = self.store.get_revision(job.current_revision_id)
        if not revision:
            raise RuntimeError("The current revision record is missing.")
        return revision
