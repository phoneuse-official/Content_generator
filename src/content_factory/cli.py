from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Sequence

import yaml

from .config import Settings, load_settings
from .models import (
    AssetRole,
    GenerationRequest,
    PackCreateRequest,
    PackKind,
    ReviewRequest,
    RevisionAction,
    RightsStatus,
)
from .runtime import Runtime, build_runtime


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="content-generator",
        description="Generate, inspect, revise, approve, and export vertical slideshow content.",
    )
    parser.add_argument("--provider", choices=("openai", "mock"), help="Override the configured provider.")
    parser.add_argument("--runtime", type=Path, help="Override the runtime data directory.")
    parser.add_argument("--pretty", action="store_true", help="Indent JSON output for humans.")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("doctor", help="Check local dependencies, credentials, and corpus readiness.")

    profiles = commands.add_parser("profiles", help="Inspect generation profiles.").add_subparsers(
        dest="profiles_command", required=True
    )
    profiles.add_parser("list", help="List generation profiles.")

    packs = commands.add_parser("packs", help="Manage reusable corpus packs.").add_subparsers(
        dest="packs_command", required=True
    )
    packs_list = packs.add_parser("list", help="List packs and immutable content hashes.")
    packs_list.add_argument("--kind", choices=[value.value for value in PackKind])
    packs_create = packs.add_parser("create", help="Create a draft pack from local files.")
    packs_create.add_argument("--kind", required=True, choices=[value.value for value in PackKind])
    packs_create.add_argument("--id", required=True)
    packs_create.add_argument("--name", required=True)
    packs_create.add_argument("--prompt-file", required=True, type=Path)
    packs_create.add_argument("--config-file", type=Path)
    packs_create.add_argument("--identity-file", type=Path)
    packs_create.add_argument("--soul-file", type=Path)
    packs_reference = packs.add_parser("add-reference", help="Attach imported assets to a pack.")
    packs_reference.add_argument("kind", choices=[value.value for value in PackKind])
    packs_reference.add_argument("pack_id")
    packs_reference.add_argument("--asset", action="append", required=True, dest="asset_ids")
    packs_generate_reference = packs.add_parser(
        "generate-reference", help="Generate and attach a canonical pack reference."
    )
    packs_generate_reference.add_argument("kind", choices=[value.value for value in PackKind])
    packs_generate_reference.add_argument("pack_id")
    generated_prompt = packs_generate_reference.add_mutually_exclusive_group(required=True)
    generated_prompt.add_argument("--prompt")
    generated_prompt.add_argument("--prompt-file", type=Path)
    packs_generate_reference.add_argument("--filename", default="generated-reference.png")
    packs_approve = packs.add_parser("approve", help="Approve a validated pack for generation.")
    packs_approve.add_argument("kind", choices=[value.value for value in PackKind])
    packs_approve.add_argument("pack_id")

    assets = commands.add_parser("assets", help="Import and inspect source/reference media.").add_subparsers(
        dest="assets_command", required=True
    )
    assets.add_parser("list", help="List imported assets.")
    assets_import = assets.add_parser("import", help="Validate and import local images or videos.")
    assets_import.add_argument("paths", type=Path, nargs="+")
    assets_import.add_argument("--role", required=True, choices=[value.value for value in AssetRole])
    assets_import.add_argument(
        "--rights", required=True, choices=[value.value for value in RightsStatus]
    )

    generate = commands.add_parser("generate", help="Run generation synchronously and return a reviewable job.")
    generate.add_argument("--profile", required=True)
    brief = generate.add_mutually_exclusive_group()
    brief.add_argument("--brief", default="")
    brief.add_argument("--brief-file", type=Path)
    generate.add_argument("--asset", action="append", default=[], dest="asset_ids")
    generate.add_argument("--decks", type=int, default=1)
    generate.add_argument("--seed", default="auto")

    jobs = commands.add_parser("jobs", help="Inspect or retry generation jobs.").add_subparsers(
        dest="jobs_command", required=True
    )
    jobs_list = jobs.add_parser("list", help="List recent jobs.")
    jobs_list.add_argument("--limit", type=int, default=100)
    jobs_show = jobs.add_parser("show", help="Show a job, current revision, artifacts, and review state.")
    jobs_show.add_argument("job_id")
    jobs_retry = jobs.add_parser("retry", help="Synchronously retry a stopped or failed job.")
    jobs_retry.add_argument("job_id")

    revise = commands.add_parser("revise", help="Create an append-only revision.").add_subparsers(
        dest="revise_command", required=True
    )
    edit = revise.add_parser("edit-text")
    _revision_target(edit, include_slide=True)
    edit.add_argument("--text", required=True)
    regenerate = revise.add_parser("regenerate-background")
    _revision_target(regenerate, include_slide=True)
    replace_background = revise.add_parser("replace-background")
    _revision_target(replace_background, include_slide=True)
    replace_background.add_argument("--asset", required=True, dest="asset_id")
    reorder = revise.add_parser("reorder")
    _revision_target(reorder, include_slide=False)
    reorder.add_argument("--slides", required=True, nargs="+", dest="slide_ids")

    review = commands.add_parser("review", help="Record explicit review decisions.").add_subparsers(
        dest="review_command", required=True
    )
    for decision in ("approve", "reject"):
        item = review.add_parser(decision)
        _revision_target(item, include_slide=True)
        item.add_argument("--note", default="")
    approve_all = review.add_parser("approve-all", help="Approve every slide if hard QA is clear.")
    approve_all.add_argument("job_id")
    approve_all.add_argument("--note", default="Agent-reviewed current revision.")

    export = commands.add_parser("export", help="Export an approved job as a publish-ready ZIP.")
    export.add_argument("job_id")
    export.add_argument("--output", type=Path, help="Copy the ZIP into this directory.")

    serve = commands.add_parser("serve", help="Start the optional loopback HTTP/UI adapter.")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    return parser


def _revision_target(parser: argparse.ArgumentParser, *, include_slide: bool) -> None:
    parser.add_argument("job_id")
    parser.add_argument("--deck", required=True, dest="deck_id")
    if include_slide:
        parser.add_argument("--slide", required=True, dest="slide_id")


def _settings(args: argparse.Namespace) -> Settings:
    settings = load_settings()
    if args.provider:
        settings = replace(settings, provider=args.provider)
    if args.runtime:
        settings = replace(settings, runtime_root=args.runtime.resolve())
    return settings


def _read_text(path: Path) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"File does not exist: {path}")
    return path.read_text(encoding="utf-8")


def _read_yaml(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    value = yaml.safe_load(_read_text(path)) or {}
    if not isinstance(value, dict):
        raise ValueError(f"Expected a YAML object: {path}")
    return value


def _doctor(settings: Settings) -> dict[str, Any]:
    corpus_exists = settings.corpus_root.is_dir()
    profiles: list[str] = []
    corpus_error = ""
    if corpus_exists:
        try:
            from .corpus import CorpusStore

            profiles = [profile.id for profile in CorpusStore(settings.corpus_root).list_profiles()]
        except Exception as exc:
            corpus_error = str(exc)
    checks = {
        "corpus": {"ok": corpus_exists and bool(profiles) and not corpus_error, "profiles": profiles, "error": corpus_error},
        "font": {"ok": settings.font_path.is_file(), "path": str(settings.font_path)},
        "ffmpeg": {"ok": shutil.which("ffmpeg") is not None, "required_for": "video imports"},
        "ffprobe": {"ok": shutil.which("ffprobe") is not None, "required_for": "video imports"},
        "provider": {
            "ok": settings.provider == "mock" or bool(os.environ.get("OPENAI_API_KEY")),
            "name": settings.provider,
            "credential": "not-required" if settings.provider == "mock" else "OPENAI_API_KEY",
        },
    }
    required = (checks["corpus"], checks["font"], checks["provider"])
    return {"ok": all(item["ok"] for item in required), "checks": checks}


def _execute(args: argparse.Namespace) -> Any:
    settings = _settings(args)
    if args.command == "doctor":
        return _doctor(settings)
    if args.command == "serve":
        import uvicorn

        from .api import create_app

        host = args.host or settings.host
        port = args.port or settings.port
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("The optional server may only bind to a loopback host.")
        uvicorn.run(create_app(replace(settings, host=host, port=port)), host=host, port=port)
        return {"ok": True}

    runtime = build_runtime(settings)
    if args.command == "profiles":
        return [profile.model_dump(mode="json") for profile in runtime.corpus.list_profiles()]
    if args.command == "packs":
        return _packs(runtime, args)
    if args.command == "assets":
        if args.assets_command == "list":
            return [asset.model_dump(mode="json") for asset in runtime.store.list_assets()]
        imported = []
        for path in args.paths:
            if not path.is_file():
                raise FileNotFoundError(f"File does not exist: {path}")
            imported.append(
                runtime.importer.import_bytes(
                    path.name,
                    path.read_bytes(),
                    AssetRole(args.role),
                    RightsStatus(args.rights),
                    origin=f"cli:{path.resolve()}",
                ).model_dump(mode="json")
            )
        return imported
    if args.command == "generate":
        notes = _read_text(args.brief_file) if args.brief_file else args.brief
        job = runtime.pipeline.create_job(
            GenerationRequest(
                profile_id=args.profile,
                notes=notes,
                asset_ids=args.asset_ids,
                deck_count=args.decks,
                seed=args.seed,
            ),
            asynchronous=False,
        )
        if job.status == "failed":
            raise RuntimeError(job.error or f"Generation failed for {job.id}.")
        return runtime.pipeline.job_detail(job.id)
    if args.command == "jobs":
        if args.jobs_command == "list":
            return [job.model_dump(mode="json") for job in runtime.store.list_jobs(args.limit)]
        if args.jobs_command == "retry":
            runtime.pipeline.run_job(args.job_id)
        detail = runtime.pipeline.job_detail(args.job_id)
        if detail["job"]["status"] == "failed":
            raise RuntimeError(detail["job"]["error"] or f"Retry failed for {args.job_id}.")
        return detail
    if args.command == "revise":
        values = vars(args)
        action = RevisionAction(
            action=args.revise_command.replace("-", "_"),
            deck_id=args.deck_id,
            slide_id=values.get("slide_id"),
            text=values.get("text"),
            slide_ids=values.get("slide_ids", []),
            asset_id=values.get("asset_id"),
        )
        return runtime.pipeline.revise(args.job_id, action).model_dump(mode="json")
    if args.command == "review":
        return _review(runtime, args)
    if args.command == "export":
        archive = runtime.pipeline.export(args.job_id)
        delivered = archive
        if args.output:
            output = args.output.resolve()
            output.mkdir(parents=True, exist_ok=True)
            delivered = output / archive.name
            shutil.copy2(archive, delivered)
        return {"job_id": args.job_id, "archive": str(delivered), "source_archive": str(archive)}
    raise RuntimeError(f"Unhandled command: {args.command}")


def _packs(runtime: Runtime, args: argparse.Namespace) -> Any:
    if args.packs_command == "list":
        return runtime.corpus.list_packs(PackKind(args.kind) if args.kind else None)
    if args.packs_command == "create":
        request = PackCreateRequest(
            id=args.id,
            kind=PackKind(args.kind),
            name=args.name,
            prompt=_read_text(args.prompt_file),
            config=_read_yaml(args.config_file),
            identity=_read_yaml(args.identity_file),
            soul=_read_text(args.soul_file) if args.soul_file else "",
        )
        return runtime.corpus.create_pack(request).model_dump(mode="json")
    if args.packs_command == "add-reference":
        manifest = None
        for asset_id in args.asset_ids:
            asset = runtime.store.get_asset(asset_id)
            if not asset:
                raise ValueError(f"Unknown asset: {asset_id}")
            manifest = runtime.corpus.add_reference(PackKind(args.kind), args.pack_id, asset)
        return manifest.model_dump(mode="json")
    if args.packs_command == "generate-reference":
        kind = PackKind(args.kind)
        manifest = runtime.corpus.load_manifest(kind, args.pack_id)
        pack_dir = runtime.corpus.pack_dir(kind, args.pack_id)
        reference_paths = [pack_dir / item.filename for item in manifest.references]
        prompt = _read_text(args.prompt_file) if args.prompt_file else args.prompt
        payload = runtime.provider.generate_image(
            "Create a clean canonical visual reference. No readable text, logos, watermarks, or UI. "
            + prompt,
            reference_paths,
            f"pack-{args.pack_id}",
        )
        role = AssetRole.PERSONA_REFERENCE if kind == PackKind.PERSONA else AssetRole.STYLE_REFERENCE
        asset = runtime.importer.import_bytes(
            args.filename,
            payload,
            role,
            RightsStatus.OWNED,
            origin=f"generated:{runtime.provider.name}",
        )
        return runtime.corpus.add_reference(kind, args.pack_id, asset).model_dump(mode="json")
    return runtime.corpus.approve(PackKind(args.kind), args.pack_id).model_dump(mode="json")


def _review(runtime: Runtime, args: argparse.Namespace) -> Any:
    if args.review_command != "approve-all":
        return runtime.pipeline.review(
            args.job_id,
            ReviewRequest(
                deck_id=args.deck_id,
                slide_id=args.slide_id,
                decision=args.review_command,
                note=args.note,
            ),
        )
    detail = runtime.pipeline.job_detail(args.job_id)
    revision = detail.get("revision")
    if not isinstance(revision, dict):
        raise ValueError("The job has no reviewable revision.")
    if any(
        issue.get("severity") == "hard"
        for issue in _all_issues(revision)
    ):
        raise ValueError("Resolve hard QA issues before approving this revision.")
    for deck in revision["decks"]:
        for slide in deck["slides"]:
            runtime.pipeline.review(
                args.job_id,
                ReviewRequest(
                    deck_id=deck["plan"]["id"],
                    slide_id=slide["slide"]["id"],
                    decision="approve",
                    note=args.note,
                ),
            )
    return runtime.pipeline.job_detail(args.job_id)


def _all_issues(revision: dict[str, Any]):
    yield from revision.get("qa_issues", [])
    for deck in revision.get("decks", []):
        yield from deck.get("qa_issues", [])
        for slide in deck.get("slides", []):
            yield from slide.get("qa_issues", [])


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        result = _execute(args)
        if args.command == "doctor" and not result["ok"]:
            print(json.dumps(result, indent=2 if args.pretty else None), file=sys.stderr)
            return 1
        if args.command != "serve":
            print(json.dumps(result, indent=2 if args.pretty else None, separators=None if args.pretty else (",", ":"), default=str))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc), "command": args.command}), file=sys.stderr)
        return 1


def run() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    run()
