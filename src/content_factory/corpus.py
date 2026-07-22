from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import yaml

from .models import (
    GenerationProfile,
    InputAsset,
    PackCreateRequest,
    PackKind,
    PackManifest,
    PackSnapshot,
    PackStatus,
    ReferenceAsset,
    RightsStatus,
)


KIND_DIRS = {
    PackKind.BRAND: "brands",
    PackKind.STYLE: "styles",
    PackKind.PERSONA: "personas",
    PackKind.FORMAT: "formats",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(value, encoding="utf-8")
    temp.replace(path)


class CorpusStore:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def pack_dir(self, kind: PackKind, pack_id: str) -> Path:
        if not pack_id or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789-" for char in pack_id):
            raise ValueError("Pack id must be a lowercase slug.")
        return self.root / KIND_DIRS[kind] / pack_id

    def load_manifest(self, kind: PackKind, pack_id: str, root: Path | None = None) -> PackManifest:
        base = root or self.pack_dir(kind, pack_id)
        path = base / "manifest.yaml"
        if not path.is_file():
            raise FileNotFoundError(f"Missing {kind} pack: {pack_id}")
        return PackManifest.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))

    def list_packs(self, kind: PackKind | None = None) -> list[dict[str, Any]]:
        kinds = [kind] if kind else list(KIND_DIRS)
        result: list[dict[str, Any]] = []
        for current_kind in kinds:
            parent = self.root / KIND_DIRS[current_kind]
            if not parent.exists():
                continue
            for child in sorted(parent.iterdir()):
                if not child.is_dir() or not (child / "manifest.yaml").is_file():
                    continue
                manifest = self.load_manifest(current_kind, child.name)
                result.append(
                    {
                        **manifest.model_dump(mode="json"),
                        "content_hash": self.content_hash(child),
                    }
                )
        return result

    def create_pack(self, request: PackCreateRequest) -> PackManifest:
        directory = self.pack_dir(request.kind, request.id)
        if directory.exists():
            raise FileExistsError(f"Pack already exists: {request.kind}/{request.id}")
        directory.mkdir(parents=True)
        identity_file = "identity.yaml" if request.kind == PackKind.PERSONA else None
        soul_file = "soul.md" if request.kind == PackKind.PERSONA else None
        config_file = (
            "format.yaml"
            if request.kind == PackKind.FORMAT
            else "config.yaml" if request.config else None
        )
        manifest = PackManifest(
            id=request.id,
            kind=request.kind,
            name=request.name,
            prompt_file="prompt.md",
            identity_file=identity_file,
            soul_file=soul_file,
            config_file=config_file,
        )
        atomic_text(directory / "prompt.md", request.prompt.strip() + "\n")
        if identity_file:
            atomic_text(directory / identity_file, yaml.safe_dump(request.identity, sort_keys=False))
            atomic_text(directory / soul_file, request.soul.strip() + "\n")
        if config_file:
            atomic_text(directory / config_file, yaml.safe_dump(request.config, sort_keys=False))
        self._write_manifest(directory, manifest)
        return manifest

    def add_reference(self, kind: PackKind, pack_id: str, asset: InputAsset) -> PackManifest:
        directory = self.pack_dir(kind, pack_id)
        manifest = self.load_manifest(kind, pack_id)
        references_dir = directory / "references"
        references_dir.mkdir(exist_ok=True)
        safe_name = f"{asset.sha256[:12]}-{Path(asset.filename).name}"
        target = references_dir / safe_name
        shutil.copy2(asset.stored_path, target)
        reference = ReferenceAsset(
            filename=f"references/{safe_name}",
            sha256=sha256_file(target),
            role=asset.role,
            rights_status=asset.rights_status,
            origin=asset.origin,
        )
        manifest.references = [
            existing for existing in manifest.references if existing.filename != reference.filename
        ] + [reference]
        manifest.status = PackStatus.DRAFT
        self._write_manifest(directory, manifest)
        return manifest

    def approve(self, kind: PackKind, pack_id: str) -> PackManifest:
        directory = self.pack_dir(kind, pack_id)
        manifest = self.load_manifest(kind, pack_id)
        prompt_path = directory / manifest.prompt_file
        if not prompt_path.is_file() or not prompt_path.read_text(encoding="utf-8").strip():
            raise ValueError("An approved pack requires a non-empty prompt document.")
        if kind == PackKind.PERSONA:
            if not manifest.references:
                raise ValueError("An approved persona requires canonical reference images.")
            if any(
                reference.rights_status not in {RightsStatus.OWNED, RightsStatus.LICENSED, RightsStatus.CONSENTED}
                for reference in manifest.references
            ):
                raise ValueError("Persona references require confirmed ownership, license, or consent.")
            if not manifest.identity_file or not (directory / manifest.identity_file).is_file():
                raise ValueError("An approved persona requires identity.yaml.")
            if not manifest.soul_file or not (directory / manifest.soul_file).read_text(encoding="utf-8").strip():
                raise ValueError("An approved persona requires soul.md.")
        for reference in manifest.references:
            path = (directory / reference.filename).resolve()
            if not path.is_file() or directory.resolve() not in path.parents:
                raise ValueError(f"Missing or unsafe reference: {reference.filename}")
            if sha256_file(path) != reference.sha256:
                raise ValueError(f"Reference changed after import: {reference.filename}")
        manifest.status = PackStatus.APPROVED
        self._write_manifest(directory, manifest)
        return manifest

    def load_profile(self, profile_id: str) -> GenerationProfile:
        path = self.root / "profiles" / f"{profile_id}.yaml"
        if not path.is_file():
            raise FileNotFoundError(f"Missing generation profile: {profile_id}")
        return GenerationProfile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))

    def list_profiles(self) -> list[GenerationProfile]:
        parent = self.root / "profiles"
        if not parent.exists():
            return []
        return [
            GenerationProfile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
            for path in sorted(parent.glob("*.yaml"))
        ]

    def snapshot_profile(self, profile: GenerationProfile, destination: Path) -> dict[str, PackSnapshot]:
        selected: list[tuple[PackKind, str]] = [
            (PackKind.BRAND, profile.brand_pack),
            (PackKind.STYLE, profile.style_pack),
            (PackKind.FORMAT, profile.format_pack),
        ]
        if profile.persona_pack:
            selected.append((PackKind.PERSONA, profile.persona_pack))
        snapshots: dict[str, PackSnapshot] = {}
        for kind, pack_id in selected:
            source = self.pack_dir(kind, pack_id)
            manifest = self.load_manifest(kind, pack_id)
            if manifest.status != PackStatus.APPROVED:
                raise ValueError(f"Pack is not approved: {kind}/{pack_id}")
            target = destination / KIND_DIRS[kind] / pack_id
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
            snapshots[kind.value] = self.snapshot_from_dir(target)
        atomic_text(
            destination / "snapshot.json",
            json.dumps(
                {key: value.model_dump(mode="json") for key, value in snapshots.items()},
                indent=2,
            )
            + "\n",
        )
        return snapshots

    def snapshot_from_dir(self, directory: Path) -> PackSnapshot:
        manifest = PackManifest.model_validate(
            yaml.safe_load((directory / "manifest.yaml").read_text(encoding="utf-8"))
        )
        identity: dict[str, Any] = {}
        config: dict[str, Any] = {}
        if manifest.identity_file:
            identity = yaml.safe_load((directory / manifest.identity_file).read_text(encoding="utf-8")) or {}
        if manifest.config_file:
            config = yaml.safe_load((directory / manifest.config_file).read_text(encoding="utf-8")) or {}
        return PackSnapshot(
            id=manifest.id,
            kind=manifest.kind,
            name=manifest.name,
            schema_version=manifest.schema_version,
            content_hash=self.content_hash(directory),
            prompt=(directory / manifest.prompt_file).read_text(encoding="utf-8"),
            identity=identity,
            soul=(directory / manifest.soul_file).read_text(encoding="utf-8")
            if manifest.soul_file
            else "",
            config=config,
            reference_paths=[str((directory / reference.filename).resolve()) for reference in manifest.references],
        )

    @staticmethod
    def content_hash(directory: Path) -> str:
        digest = hashlib.sha256()
        for path in sorted(candidate for candidate in directory.rglob("*") if candidate.is_file()):
            digest.update(path.relative_to(directory).as_posix().encode())
            digest.update(path.read_bytes())
        return digest.hexdigest()

    @staticmethod
    def _write_manifest(directory: Path, manifest: PackManifest) -> None:
        atomic_text(
            directory / "manifest.yaml",
            yaml.safe_dump(manifest.model_dump(mode="json"), sort_keys=False),
        )
